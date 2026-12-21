"""Adapt a trusted, digest-pinned Playbooks artifact for offline review."""

from copy import deepcopy
from collections import Counter
from decimal import Decimal
import hashlib
import json
import re

import rfc8785

from .documents import VERSION, StaticBinding, load_yaml

MULTUS = "k8s.v1.cni.cncf.io/networks"
POLICY = "static-whole-node-v2"
SHARED_NIC_ADVISORY = (
    "A whole-node GPU request excludes other replicas using the same dedicated GPU pool. "
    "It does not reserve NICs. Administrators and users must coordinate other NIC consumers."
)
ORDER = ("unsupported", "incompatible", "indeterminate", "compatible_with_warnings", "compatible")


def digest(data):
    return (
        "sha256:"
        + hashlib.sha256(data if isinstance(data, bytes) else rfc8785.dumps(data)).hexdigest()
    )


def quantity(value, *, cpu):
    """Only accept the exact CPU and memory units supported by this adapter."""
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([A-Za-z]*)", str(value))
    factors = (
        {"": 1000, "m": 1}
        if cpu
        else {"": 1, "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}
    )
    if not match or match[2] not in factors:
        raise ValueError("Unsupported resource quantity")
    result = Decimal(match[1]) * factors[match[2]]
    if result <= 0 or result != int(result):
        raise ValueError("Expected positive whole millicores or bytes")
    return int(result)


class Findings:
    def __init__(self):
        self.rows = []

    def add(self, decision, field, code, message, role="all"):
        rank = ORDER.index(decision)
        reason = dict(
            role=role,
            field=field,
            code=code,
            message=message,
            severity="warning" if decision == "compatible_with_warnings" else "error",
        )
        self.rows.append((rank, reason))

    def require(self, fact, field, code, message):
        if fact is None:
            self.add("indeterminate", field, "missing_evidence", "Required evidence is missing.")
        elif not fact:
            self.add("incompatible", field, code, message)

    def result(self, node_type, revision):
        self.rows.sort(key=lambda x: (x[0], x[1]["role"], x[1]["field"], x[1]["code"]))
        return dict(
            apiVersion=VERSION,
            kind="CompatibilityResult",
            nodeType=node_type,
            evaluatedRevision=revision,
            decision=ORDER[self.rows[0][0]] if self.rows else "compatible",
            reasons=[r for _, r in self.rows],
            conflicts=[
                dict(
                    role=r["role"],
                    field=r["field"],
                    summary=r["message"],
                    blocking=r["severity"] == "error",
                )
                for _, r in self.rows
                if r["code"] in ("network_rate_discrepancy", "gpudirect_conflict")
            ],
        )


def match_rates(req, net, findings):
    """Only observed rates are comparable to the recipe; throughput is path evidence."""
    ports = net.ports
    observed = {p.observedMbps for p in ports}
    if req.referenceMbps is None:
        if not req.manualReplay:
            findings.add(
                "indeterminate",
                "source.network.referenceMbps",
                "missing_evidence",
                "Multi-node reference is missing per-port speed.",
            )
        else:
            target = ""
            if len(observed) == 1 and None not in observed:
                target = f" Target reports {len(ports)} × {next(iter(observed)) / 1000:g} Gbps."
            findings.add(
                "compatible_with_warnings",
                "source.network.referenceMbps",
                "network_speed_unknown",
                "The recipe's hardware profile does not specify per-port speed."
                + target
                + " Equivalent network performance is unverified.",
            )
    elif any(rate is not None and rate < req.referenceMbps for rate in observed):
        findings.add(
            "compatible_with_warnings",
            "network.speed",
            "network_speed_below_reference",
            "At least one observed port rate is below the reference. This is not a throughput limit.",
        )
    if None in observed:
        findings.add(
            "compatible_with_warnings",
            "site.network.ports.speedMbps",
            "network_speed_unknown",
            "One or more target ports have no observed speed.",
        )

    differences = Counter(
        (p.advertisedMbps, p.observedMbps)
        for p in ports
        if p.advertisedMbps and p.observedMbps and p.advertisedMbps != p.observedMbps
    )
    for (advertised, rate), count in sorted(differences.items()):
        findings.add(
            "compatible_with_warnings",
            "site.network.ports",
            "network_rate_discrepancy",
            f"{count} participating port(s): advertised {advertised / 1000:g} Gbps, "
            f"observed {rate / 1000:g} Gbps. Verify the rate basis before comparing performance.",
        )
    by_nad = {p.nad: p for p in ports}
    higher = set()
    for sample in net.measurements + (net.gpudirect.transfers if net.gpudirect else []):
        if sample.measuredMbps is None:
            continue
        for nad in (sample.sourceNad, sample.destinationNad):
            port = by_nad[nad]
            if port.observedMbps and sample.measuredMbps > port.observedMbps:
                higher.add(port.slot)
    if higher:
        findings.add(
            "compatible_with_warnings",
            "site.network.measurements",
            "network_rate_discrepancy",
            "One-way measured throughput exceeded the observed rate for "
            + ", ".join(sorted(higher))
            + ". This evidence applies only to the tested paths.",
        )


def match_direct(req, net, findings, required_paths):
    evidence = net.gpudirect
    method = evidence.registration if evidence else None
    required = req.gpudirect == "required"
    field = "site.network.gpudirect"
    if not method:
        if required:
            findings.add(
                "indeterminate",
                field,
                "missing_evidence",
                "GPUDirect requires a reviewed registration method.",
            )
        return
    state = evidence.status(method, required_paths)
    check = evidence.checks[method]
    if state in ("unsupported", "failed") and evidence.declared is True:
        findings.add(
            ("unsupported" if state == "unsupported" else "incompatible")
            if required
            else "compatible_with_warnings",
            field,
            "gpudirect_conflict",
            f"{method} declaration contradicts {state} evidence.",
        )
    if required and state not in ("expected", "declared", "validated"):
        decision = {
            "unsupported": "unsupported",
            "failed": "incompatible",
            "disabled": "incompatible",
            "unknown": "indeterminate",
        }[state]
        detail = ", ".join(check.blockers + check.missing + check.diagnostics)
        findings.add(
            decision,
            field,
            "gpudirect_" + state,
            f"{method}: {state}." + (f" Review: {detail}." if detail else ""),
        )


def match_network(binding, findings):
    req, net = binding.source.network, binding.site.network
    if req.transport == "none":
        return {}, []
    if req.transport != "roce":
        findings.add(
            "unsupported",
            "network.transport",
            "unsupported_binding",
            "Only RoCE is supported for distributed serving.",
        )
        return {}, []
    if not net:
        findings.add("indeterminate", "network", "missing_binding", "No site network binding.")
        return {}, []
    findings.require(
        net.transport == req.transport, "network.transport", "transport", "Transport differs."
    )
    findings.require(net.rdma, "network.rdma", "rdma_capability", "RDMA is unavailable.")
    findings.require(
        net.allToAll,
        "network.allToAll",
        "fabric_connectivity",
        "Participating ports do not have all-to-all reachability.",
    )
    slots = {p.slot for p in net.ports}
    if len(slots) != len(net.ports):
        findings.add(
            "incompatible", "network.ports", "port_layout", "Duplicate participating port."
        )
    findings.require(
        req.portsPerNode and len(slots) == req.portsPerNode,
        "network.portsPerNode",
        "port_layout",
        "Participating port count must match exactly.",
    )
    match_direct(req, net, findings, binding.required_paths())
    match_rates(req, net, findings)
    if net.mode == "composite":
        # bind() writes the pair key once per GPU. The driver owns both
        # components, claim preparation and interface setup.
        return {}, []
    resources = {}
    if net.mode == "shared":
        # roles() enforces TP == physical GPU count; live inventory also checks
        # the device-plugin supply. RDMA share counts do not reserve NICs.
        if binding.site.dedicated is not True or binding.site.gpuResource != "nvidia.com/gpu":
            findings.add(
                "indeterminate" if binding.site.dedicated is None else "incompatible",
                "network.exclusivePorts",
                "port_exclusivity",
                "Shared host-device placement requires a dedicated whole-node GPU allocation.",
            )
        elif not net.exclusivePorts:
            findings.add(
                "compatible_with_warnings",
                "network.exclusivePorts",
                "external_nic_coordination",
                SHARED_NIC_ADVISORY,
            )
        if net.resource and net.unitsPerPod:
            resources[net.resource] = str(net.unitsPerPod)
            findings.require(
                net.unitsPerPod <= net.allocatableUnits
                if net.allocatableUnits is not None
                else None,
                "network.allocatableUnits",
                "insufficient_network_units",
                "Shared resource demand exceeds per-node supply.",
            )
        else:
            findings.add(
                "indeterminate",
                "network.resource",
                "missing_binding",
                "Shared resource key and units per pod required.",
            )
    attachments = []
    for port in net.ports:
        if net.mode == "sriov":
            if not port.vfResource:
                findings.add(
                    "indeterminate", port.slot, "missing_binding", "Missing per-port VF resource."
                )
            elif port.vfResource in resources:
                findings.add(
                    "unsupported",
                    port.slot,
                    "unsupported_binding",
                    "Pooled VFs cannot establish distinct port coverage.",
                )
            else:
                resources[port.vfResource] = "1"
        if not port.nad:
            findings.add("indeterminate", port.slot, "missing_binding", "Missing RoCE NAD.")
        attachments.append({"name": port.nad, "interface": port.interface})
    for field in ("name", "interface"):
        values = [a[field] for a in attachments if a[field] is not None]
        if len(set(values)) != len(values):
            findings.add(
                "unsupported",
                f"network.{field}",
                "unsupported_binding",
                "Each port needs a distinct NAD and interface.",
            )
    if any(p.interface in ("eth0", "lo") for p in net.ports):
        findings.add("incompatible", "network.interface", "port_layout", "Reserved pod interface.")
    if {binding.site.gpuResource, binding.source.gpuResource} & resources.keys():
        findings.add(
            "incompatible",
            "network.resource",
            "duplicate_writer",
            "GPU and network allocations overlap.",
        )
    return resources, attachments


def roles(manifest, binding, findings):
    """Return only the supported uniform TP or TP×PP launch shape."""
    if (manifest.get("kind"), manifest.get("apiVersion")) != (
        "LLMInferenceService",
        "serving.kserve.io/v1alpha2",
    ):
        raise ValueError("Expected a v1alpha2 LLMInferenceService")
    spec = manifest["spec"]
    layout = spec["parallelism"]
    tp, pp = layout["tensor"], layout.get("pipeline", 1)
    if any(type(n) is not int or n <= 0 for n in (tp, pp, spec["replicas"])):
        raise ValueError("Invalid parallelism or replica count")
    if (
        set(layout) - {"tensor", "pipeline"}
        or pp not in (1, 2)
        or spec["replicas"] != 1
        or ("worker" in spec) != (pp == 2)
        or any(k in spec for k in ("prefill", "scaling"))
        or (pp == 2) != (binding.source.network.transport != "none")
    ):
        findings.add(
            "unsupported",
            "spec",
            "unsupported_layout",
            "Expected one aggregate TP replica or two networked pipeline stages.",
        )
        return []
    site = binding.site
    findings.require(
        site.nodes >= pp, "nodes", "insufficient_nodes", "Not enough distinct nodes for the stages."
    )
    findings.require(
        site.gpusPerNode == tp,
        "gpusPerNode",
        "gpus_per_node",
        "A whole-node TP stage requires an exact GPU count.",
    )
    match_domains(site, findings)
    return (
        [("template", "leader"), ("worker", "worker")] if pp == 2 else [("template", "aggregate")]
    )


def match_domains(site, findings):
    if site.accelerator.interconnect.lower() == "nvlink" and site.gpusPerNode > 1:
        if site.domainSizes is None:
            findings.add(
                "indeterminate",
                "domainSizes",
                "missing_evidence",
                "NVLink domain membership is unknown.",
            )
        elif len(site.domainSizes) != 1:
            findings.add(
                "unsupported",
                "domainSizes",
                "untested_nvlink_domains",
                "Split NVLink domains require matching performance evidence. Do not treat them as one TP group.",
            )


def match_capacity(requests, cpu, memory, role, findings):
    for field, available in (("cpu", cpu), ("memory", memory)):
        if quantity(requests[field], cpu=field == "cpu") > available:
            findings.add(
                "incompatible",
                field,
                "insufficient_" + field,
                "Per-pod request exceeds node capacity.",
                role,
            )


def match_pod(pod, key, role, cpu, memory, findings):
    """Shared placement and resource checks for screening and manifest adaptation."""
    if not isinstance(pod.get("containers"), list):
        raise ValueError("Missing serving containers")
    if MULTUS in pod.get("metadata", {}).get("annotations", {}) or MULTUS in pod.get(
        "annotations", {}
    ):
        findings.add(
            "unsupported", key, "duplicate_writer", "Pod already selects Multus networks.", role
        )
    if (
        len(pod["containers"]) != 1
        or pod["containers"][0]["name"] != "main"
        or any(
            k in pod
            for k in (
                "initContainers",
                "resourceClaims",
                "nodeName",
                "hostNetwork",
                "overhead",
            )
        )
    ):
        findings.add(
            "unsupported",
            key,
            "unsupported_layout",
            "Expected a single main container with no additional placement or allocation rules.",
            role,
        )
        return False
    resources = pod["containers"][0]["resources"]
    if "claims" in resources:
        findings.add("unsupported", key, "unsupported_binding", "Unexpected resource claim.", role)
    match_capacity(resources["requests"], cpu, memory, role, findings)
    return True


def bind(manifest, binding, findings, placement):
    site, source = binding.site, binding.source
    spec, meta = manifest["spec"], manifest["metadata"]
    findings.require(
        site.dedicated, "dedicated", "sharing_mode", "Only dedicated whole GPUs are supported."
    )
    for field in ("vendor", "model", "variant", "interconnect"):
        if getattr(source.accelerator, field) != getattr(site.accelerator, field):
            code = "gpu_interconnect" if field == "interconnect" else "accelerator_variant"
            findings.add(
                "incompatible", f"accelerator.{field}", code, f"Accelerator {field} differs."
            )
    resources, attachments = match_network(binding, findings)
    resources[site.gpuResource] = str(site.gpusPerNode)
    if MULTUS in meta.get("annotations", {}) or MULTUS in spec.get("annotations", {}):
        findings.add(
            "unsupported",
            "metadata.annotations",
            "duplicate_writer",
            "Existing network selections require review.",
        )
    if attachments:
        meta.setdefault("annotations", {})[MULTUS] = (
            "[\n"
            + ",\n".join("  " + json.dumps(a, separators=(",", ":")) for a in attachments)
            + "\n]"
        )
    meta["namespace"] = site.project
    layout = roles(manifest, binding, findings)
    effective = placement.resolve(spec, layout, site.nodeSelector, findings)
    for key, role in layout:
        pod = spec[key]
        target = effective.get(role, {})
        floor = target.get("nodeFloor", {})
        if (
            source.network.gpudirect == "required"
            and site.network
            and site.network.gpudirect
            and site.network.gpudirect.registration == "dma-buf"
            and any(
                env.get("name") == "NCCL_DMABUF_ENABLE" and env.get("value") == "0"
                for container in pod.get("containers", [])
                for env in container.get("env", [])
            )
        ):
            findings.add(
                "incompatible",
                "NCCL_DMABUF_ENABLE",
                "gpudirect_conflict",
                "Workload disables the reviewed DMA-BUF method.",
                role,
            )
        if not match_pod(
            pod,
            key,
            role,
            floor.get("allocatableMilliCPU", site.allocatableMilliCPU),
            floor.get("allocatableBytes", site.allocatableBytes),
            findings,
        ):
            continue
        pod["nodeSelector"] = target.get("nodeSelector", site.nodeSelector).copy()
        if "affinity" in target:
            pod["affinity"] = deepcopy(target["affinity"])
        r = pod["containers"][0]["resources"]
        for side in ("requests", "limits"):
            values = r[side]
            if str(values.get(source.gpuResource)) != str(spec["parallelism"]["tensor"]) or set(
                values
            ) - {"cpu", "memory", source.gpuResource}:
                findings.add(
                    "unsupported",
                    f"{key}.{side}",
                    "unsupported_binding",
                    "Expected one source resource unit per GPU and no other device allocations.",
                    role,
                )
                continue
            del values[source.gpuResource]
            values.update(resources)
    return effective


def changes(before, after, path=""):
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in before:
                yield dict(op="add", path=child, after=after[key])
            elif key not in after:
                yield dict(op="remove", path=child, before=before[key])
            else:
                yield from changes(before[key], after[key], child)
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for index, (a, b) in enumerate(zip(before, after)):
            yield from changes(a, b, f"{path}/{index}")
    elif before != after:
        yield dict(op="replace", path=path, before=before, after=after)


def adapt(
    artifact: bytes,
    profile: dict,
    *,
    reader=None,
    approved=(),
    node_selector=None,
    role_selectors=None,
    required_affinity=None,
    role_affinities=None,
) -> dict:
    """Return an offline review result. The profile must come from a trusted administrator."""
    from .placement import Placement

    return _adapt(
        artifact,
        profile,
        Placement(reader, node_selector, role_selectors, required_affinity, role_affinities),
        reader=reader,
        approved=approved,
    )


def _adapt(artifact, profile, placement, *, reader=None, approved=()):
    binding = StaticBinding.model_validate(profile)
    findings = Findings()
    source = digest(artifact)
    inputs = {"artifact": source, "profile": digest(profile)}
    if approved and reader is None:
        raise ValueError("Live approval requires an inventory reader")
    if binding.kind == "DiscoveredBinding" and reader is None:
        findings.add(
            "indeterminate",
            "inventory.revision",
            "unapproved_revision",
            "A discovered binding requires live inventory and a matching approval.",
        )
    if reader is not None:
        from .inventory import inspect_pool

        observation = inspect_pool(reader, profile)
        inputs["inventory"] = observation.revision
        observation.resolve(binding, findings, approved)
        placement.register(binding.site.nodeSelector, observation.facts)
    effective = {}
    if source != binding.source.artifactDigest:
        findings.add(
            "indeterminate",
            "source",
            "stale_revision",
            "Artifact does not match the approved digest.",
        )
    else:
        original = load_yaml(artifact)
        # Reject YAML values outside the canonical JSON domain before making a diff.
        rfc8785.dumps(original)
        meta = original.get("metadata")
        if not isinstance(meta, dict) or not isinstance(meta.get("name"), str) or not meta["name"]:
            raise ValueError("Missing manifest name")
        if not isinstance(original.get("spec"), dict) or not original["spec"].get("model"):
            raise ValueError("Missing serving model")
        manifest = deepcopy(original)
        try:
            effective = bind(manifest, binding, findings, placement)
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError("Malformed serving manifest") from exc
    if effective:
        inputs["placement"] = digest(effective)
    revision = digest({"policy": POLICY, **inputs})
    compatibility = findings.result(binding.site.nodeType, revision)
    if effective:
        compatibility["placement"] = effective
    result = dict(
        apiVersion=VERSION,
        kind="ManifestAdaptationResult",
        inputs=inputs,
        compatibility=compatibility,
    )
    if compatibility["decision"] in ("compatible", "compatible_with_warnings"):
        result.update(
            manifest=manifest,
            manifestDigest=digest(manifest),
            diff=list(changes(original, manifest)),
        )
    return result
