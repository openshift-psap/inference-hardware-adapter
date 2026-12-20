"""On-demand, read-only inspection of administrator-selected device-plugin pools."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode

from .core import Findings, digest, match_domains, match_network, quantity
from .documents import VERSION, StaticBinding


class InventoryError(Exception):
    """A failed read is never an empty inventory. Do not echo kubectl diagnostics."""


@dataclass(frozen=True)
class Kubernetes:
    kubeconfig: Path
    executable: str = "oc"

    def get(self, path):
        try:
            reply = subprocess.run(
                [
                    self.executable,
                    f"--kubeconfig={self.kubeconfig}",
                    "--request-timeout=15s",
                    "get",
                    "--raw",
                    path,
                ],
                capture_output=True,
                timeout=20,
                check=True,
            )
            return json.loads(reply.stdout)
        except subprocess.CalledProcessError as exc:
            denied = any(word in exc.stderr.lower() for word in (b"forbidden", b"unauthorized"))
            raise InventoryError("forbidden" if denied else "lookup_failed") from exc
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            raise InventoryError("lookup_failed") from exc


def list_objects(reader, path, **params):
    items = []
    seen = set()
    version = None
    while True:
        page = reader.get(path + "?" + urlencode({"limit": 250, **params}))
        meta = page.get("metadata", {})
        rv = meta.get("resourceVersion")
        if not rv or (version and version != rv) or not isinstance(page.get("items"), list):
            raise InventoryError("incomplete_list")
        version = rv
        items.extend(page["items"])
        cursor = meta.get("continue")
        if not cursor:
            if meta.get("remainingItemCount"):
                raise InventoryError("incomplete_list")
            return items
        if cursor in seen:
            raise InventoryError("incomplete_list")
        seen.add(cursor)
        params["continue"] = cursor


def node_facts(node, selector, gpu_resource, keys=()):
    meta = node["metadata"]
    labels = meta["labels"]
    status = node["status"]
    alloc = status["allocatable"]
    if not meta.get("uid") or not all(labels.get(k) == v for k, v in selector.items()):
        raise InventoryError("selector_mismatch")
    ready = any(c["type"] == "Ready" and c["status"] == "True" for c in status["conditions"])
    product = labels.get("nvidia.com/gpu.product")
    sharing = labels.get("nvidia.com/gpu.sharing-strategy")
    replicas = labels.get("nvidia.com/gpu.replicas")
    mig = labels.get("nvidia.com/mig.config")
    dedicated = None
    if (
        sharing not in (None, "none")
        or replicas not in (None, "1")
        or mig not in (None, "all-disabled")
        or labels.get("nvidia.com/vgpu.present") == "true"
        or any(k.startswith("nvidia.com/mig-") and int(v) > 0 for k, v in alloc.items())
    ):
        dedicated = False
    elif (
        sharing == "none"
        and replicas == "1"
        and (
            labels.get("nvidia.com/mig.capable") == "false"
            or (mig == "all-disabled" and labels.get("nvidia.com/mig.config.state") == "success")
        )
    ):
        dedicated = True
    return {
        "uid": meta["uid"],
        "ready": ready
        and not node.get("spec", {}).get("unschedulable", False)
        and not meta.get("deletionTimestamp"),
        "product": product,
        "count": int(labels["nvidia.com/gpu.count"])
        if labels.get("nvidia.com/gpu.count")
        else None,
        "gpuUnits": int(alloc.get(gpu_resource, "0")),
        "dedicated": dedicated,
        "memoryMiB": labels.get("nvidia.com/gpu.memory"),
        "instanceType": labels.get("node.kubernetes.io/instance-type"),
        "arch": status["nodeInfo"]["architecture"],
        "allocatableMilliCPU": quantity(alloc["cpu"], cpu=True),
        "allocatableBytes": quantity(alloc["memory"], cpu=False),
        "units": {k: int(alloc.get(k, "0")) for k in keys},
    }


def project_nads(reader, project):
    return list_objects(
        reader, f"/apis/k8s.cni.cncf.io/v1/namespaces/{project}/network-attachment-definitions"
    )


def shared_pools(reader):
    """Policy declares shared-device semantics; resource names alone do not."""
    pools = {}
    for obj in list_objects(reader, "/apis/mellanox.com/v1alpha1/nicclusterpolicies"):
        plugin = obj["spec"].get("rdmaSharedDevicePlugin")
        if (
            not plugin
            or obj["metadata"].get("deletionTimestamp")
            or obj.get("status", {}).get("state") != "ready"
        ):
            continue
        for config in json.loads(plugin["config"])["configList"]:
            if not config.get("resourcePrefix"):
                continue
            key = f"{config['resourcePrefix']}/{config['resourceName']}"
            if key in pools:
                raise InventoryError("ambiguous_shared_resource")
            pools[key] = digest([obj["metadata"]["uid"], plugin.get("version"), config])
    return pools


def pci_address(value):
    if isinstance(value, str) and re.fullmatch(
        r"[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]", value, re.I
    ):
        return value.lower()
    return None


def snapshot_pin(facts, devices):
    return digest({"nodes": sorted(n["uid"] for n in facts), "ports": devices})


def inspect_nads(reader, site, findings):
    return inspect_network_nads(reader, site.project, site.network, findings)


def inspect_network_nads(reader, project, net, findings):
    if not net or net.mode == "composite":
        return {}, {}
    wanted = {p.nad for p in net.ports if p.nad}
    pins = {}
    seen_devices = {}
    for obj in project_nads(reader, project):
        meta = obj["metadata"]
        name = meta["name"]
        if name not in wanted:
            continue
        if name in pins or meta["namespace"] != project or not meta.get("uid"):
            raise InventoryError("ambiguous_attachment")
        if meta.get("deletionTimestamp"):
            continue
        config = json.loads(obj["spec"]["config"])
        writer = meta.get("annotations", {}).get("k8s.v1.cni.cncf.io/resourceName")
        pins[name] = digest([meta["uid"], config, writer])
        if writer is not None:
            findings.add(
                "unsupported",
                "network.attachments",
                "duplicate_writer",
                "Resource injection may duplicate a manifest-owned request.",
            )
        chain = config.get("plugins", [config])
        expected = "host-device" if net.mode == "shared" else "sriov"
        if not chain or chain[0].get("type") != expected:
            findings.add(
                "unsupported",
                "network.attachments",
                "unsupported_binding",
                f"Expected {expected} attachment.",
            )
        elif expected == "host-device":
            device = pci_address(chain[0].get("pciBusID"))
            if not device or device in seen_devices:
                findings.add(
                    "indeterminate",
                    "network.attachments",
                    "missing_binding",
                    "Require distinct PCI addresses for host-device selections.",
                )
            else:
                seen_devices[device] = name
    if wanted - pins.keys():
        findings.add(
            "indeterminate",
            "network.attachments",
            "missing_binding",
            "One or more requested NADs are absent from this project.",
        )
    return pins, seen_devices


@dataclass
class Observation:
    revision: str
    facts: list[dict]
    attachments: dict
    findings: Findings

    def summary(self, binding):
        # Aggregate only. UID set, BDFs, node names and raw NAD configs stay private.
        groups = Counter(
            (x["product"], x["count"], x["dedicated"], x["instanceType"], x["arch"], x["memoryMiB"])
            for x in self.facts
        )
        review = Findings()
        review.rows.extend(self.findings.rows)
        match_domains(binding.site, review)
        match_network(binding, review)
        return {
            "nodeType": binding.site.nodeType,
            "revision": self.revision,
            "classes": [
                dict(
                    product=p,
                    gpusPerNode=n,
                    dedicated=d,
                    instanceType=t,
                    architecture=a,
                    observedMemoryMiB=m,
                    nodes=count,
                )
                for (p, n, d, t, a, m), count in groups.items()
            ],
            "readyNodes": sum(x["ready"] for x in self.facts),
            "nodeFloor": {
                field: min(x[field] for x in self.facts)
                for field in ("gpuUnits", "allocatableMilliCPU", "allocatableBytes")
            }
            if self.facts
            else None,
            "resourceFloor": {
                key: min(x["units"][key] for x in self.facts) for key in self.facts[0]["units"]
            }
            if self.facts
            else {},
            "attachments": self.attachments,
            "gpudirect": {
                method: {
                    "status": binding.site.network.gpudirect.status(
                        method, binding.required_paths()
                    ),
                    "fullMeshPaths": binding.required_paths(),
                    **binding.site.network.gpudirect.coverage(method),
                    **check.model_dump(),
                }
                for method, check in binding.site.network.gpudirect.checks.items()
            }
            if binding.site.network and binding.site.network.gpudirect
            else None,
            "gpuTransfers": [
                t.model_dump(exclude_none=True) for t in binding.site.network.gpudirect.transfers
            ]
            if binding.site.network and binding.site.network.gpudirect
            else [],
            "portRates": [
                {"slot": p.slot, "advertisedMbps": p.advertisedMbps, "observedMbps": p.observedMbps}
                for p in binding.site.network.ports
            ]
            if binding.site.network
            else [],
            "measurements": [sample.model_dump() for sample in binding.site.network.measurements]
            if binding.site.network
            else [],
            "reviewRequired": ["accelerator variant", "interconnect and domain layout"]
            + (
                ["port mapping and speed", "all-to-all reachability", "allocation units"]
                if binding.site.network
                else []
            ),
            "issues": review.result(binding.site.nodeType, self.revision)["reasons"],
        }

    def resolve(self, binding, findings, approved):
        findings.rows.extend(self.findings.rows)
        if self.revision not in approved:
            findings.add(
                "indeterminate",
                "inventory.revision",
                "unapproved_revision",
                "The current hardware and network binding has not been approved.",
            )
        if not self.facts:
            return
        site = binding.site
        site.nodes = len(self.facts)
        site.allocatableMilliCPU = min(x["allocatableMilliCPU"] for x in self.facts)
        site.allocatableBytes = min(x["allocatableBytes"] for x in self.facts)
        if (
            binding.source.network.transport != "none"
            and site.network
            and site.network.mode == "shared"
            and site.network.resource
        ):
            site.network.allocatableUnits = (
                min(x["units"][site.network.resource] for x in self.facts) or None
            )


def inspect_pool(reader, profile):
    binding = StaticBinding.model_validate(profile)
    site = binding.site
    if binding.source.network.transport == "none":
        site.network = None
    findings = Findings()
    selector = ",".join(f"{k}={v}" for k, v in sorted(site.nodeSelector.items()))
    try:
        nodes = list_objects(reader, "/api/v1/nodes", labelSelector=selector)
        keys = set()
        if site.network:
            keys = {
                key
                for key in [site.network.resource, *(p.vfResource for p in site.network.ports)]
                if key
            }
        facts = sorted(
            (node_facts(n, site.nodeSelector, site.gpuResource, keys) for n in nodes),
            key=lambda x: x["uid"],
        )
        if len({f["uid"] for f in facts}) != len(facts):
            raise InventoryError("duplicate_node")
        attachments, devices = inspect_nads(reader, site, findings)
        if binding.snapshot and binding.snapshot.membership != snapshot_pin(facts, devices):
            findings.add(
                "indeterminate",
                "snapshot.membership",
                "stale_revision",
                "Node or port membership changed. Collect fresh topology evidence.",
            )
        policy = None
        if binding.kind == "DiscoveredBinding" and site.network and site.network.mode == "shared":
            policy = shared_pools(reader).get(site.network.resource)
            if not policy:
                findings.add(
                    "indeterminate",
                    "network.resource",
                    "missing_binding",
                    "Shared RDMA resource is not backed by a ready network policy.",
                )
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        raise InventoryError("invalid_inventory") from exc
    evidence = {"binding": profile, "nodes": facts, "nads": attachments, "policy": "inventory-v1"}
    if policy:
        evidence["networkPolicy"] = policy
    revision = digest(evidence)
    if not facts:
        findings.add("incompatible", "nodes", "insufficient_nodes", "No nodes match the selector.")
        return Observation(revision, facts, attachments, findings)
    if site.gpuResource != "nvidia.com/gpu" or site.accelerator.vendor.lower() != "nvidia":
        findings.add(
            "unsupported",
            "gpuResource",
            "unsupported_binding",
            "Discovery requires NVIDIA GPU device-plugin resources.",
        )
    if not all(x["ready"] for x in facts):
        findings.add(
            "indeterminate",
            "nodes",
            "missing_evidence",
            "Selected nodes include a cordoned, terminating or unready member.",
        )
    if any(x["count"] is None or not x["product"] or x["dedicated"] is None for x in facts):
        findings.add(
            "indeterminate",
            "accelerator",
            "missing_evidence",
            "GPU identity, physical count or sharing mode is unknown.",
        )
    if any(x["dedicated"] is False for x in facts):
        findings.add(
            "incompatible",
            "dedicated",
            "sharing_mode",
            "Selected nodes include shared or partitioned GPUs.",
        )
    if any(
        x["gpuUnits"] != site.gpusPerNode or x["count"] not in (None, site.gpusPerNode)
        for x in facts
    ):
        findings.add(
            "incompatible",
            "gpusPerNode",
            "gpus_per_node",
            "GPU counts do not match the selected class on every node.",
        )
    model = site.accelerator.model
    allowed = {f"NVIDIA-{model}", f"NVIDIA-{model}-{site.accelerator.variant}"}
    if any(x["product"] and x["product"] not in allowed for x in facts):
        findings.add(
            "incompatible",
            "accelerator",
            "accelerator_variant",
            "Unexpected GPU product for this binding.",
        )
    for field in ("product", "instanceType", "arch"):
        if len({x[field] for x in facts}) > 1:
            findings.add(
                "indeterminate",
                field,
                "conflicting_evidence",
                "Selector covers heterogeneous nodes.",
            )
    required = site.network.unitsPerPod if site.network and site.network.mode == "shared" else 1
    if any(count < (required or 1) for x in facts for count in x["units"].values()):
        findings.add(
            "incompatible",
            "network.resources",
            "insufficient_network_units",
            "A required resource is not advertised on every node.",
        )
    return Observation(revision, facts, attachments, findings)


def report_summary(report):
    """Legacy RHAII reports lack node UIDs. Never promote their counts to live evidence."""
    records = []
    try:
        for node in report["nodes"]:
            for result in node.get("results", []):
                if result["name"] != "gpu_nic_topology" or not result.get("details"):
                    continue
                stamp = datetime.fromisoformat(node["timestamp"])
                counts = [result["details"][k] for k in ("gpu_count", "nic_count")]
                if stamp.tzinfo is None or any(type(n) is not int or n < 0 for n in counts):
                    raise ValueError
                records.append(
                    dict(observedAt=stamp.isoformat(), gpuCount=counts[0], nicCount=counts[1])
                )
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise InventoryError("invalid_report") from exc
    return {"binding": "unverified", "records": records}


def inventory_document(reader, profiles, report=None):
    pools = []
    for profile in profiles:
        binding = StaticBinding.model_validate(profile)
        pools.append(inspect_pool(reader, profile).summary(binding))
    result = dict(
        apiVersion=VERSION,
        kind="InventoryReview",
        observedAt=datetime.now(timezone.utc).isoformat(),
        pools=pools,
    )
    if report is not None:
        result["rhaii"] = report_summary(report)
    return result
