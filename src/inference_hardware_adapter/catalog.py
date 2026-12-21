"""Screen Playbooks entries against locally approved hardware, without rendering."""

from collections import Counter

from .class_review import review_classes
from .core import Findings, MULTUS, ORDER, POLICY, SHARED_NIC_ADVISORY, _adapt, digest, match_pod
from .discovery import Selection, _source, validate_layout
from .documents import PAIR, VERSION, StaticBinding, load_yaml
from .inventory import InventoryError
from .placement import Placement
from .playbooks import _resolve, verified_entry
from .platforms import discover_rhoai, platform_fit


def _network(network, hardware, findings, replay_ports=None):
    if not network.get("inter_node_transport") or network.get("rdma") is None:
        findings.add(
            "indeterminate",
            "source.network",
            "missing_reference_network",
            "Reference transport or RDMA requirement is missing.",
        )
        return
    if network.get("inter_node_transport") != "roce" or network.get("rdma") is not True:
        findings.add(
            "unsupported",
            "network",
            "unsupported_reference_network",
            "Distributed matching requires a RoCE RDMA reference.",
        )
        return
    count = network.get("ports_per_node")
    speed = network.get("link_speed_gbps")
    if count is not None and (type(count) is not int or count <= 0):
        raise ValueError("Invalid port count")
    if speed is not None and (
        type(speed) not in (int, float) or speed <= 0 or int(speed * 1000) != speed * 1000
    ):
        raise ValueError("Invalid link speed")
    if replay_ports is not None:
        if count is not None and count != replay_ports:
            raise InventoryError("reference_port_count_conflict")
        count = replay_ports
    elif count is None or speed is None:
        findings.add(
            "indeterminate",
            "source.network",
            "missing_reference_network",
            "Supply the reference port count and per-port speed.",
        )
    if network.get("gpudirect", "unconstrained") not in ("required", "unconstrained"):
        raise ValueError("Invalid registration requirement")
    ports = hardware["rdmaPorts"]
    active = [p for p in ports or [] if p["layer"] == "Ethernet" and p["state"] == "ACTIVE"]
    if not ports or any(not p["layer"] or not p["state"] for p in ports):
        findings.add(
            "indeterminate",
            "network.ports",
            "missing_evidence",
            "RDMA port visibility is incomplete.",
        )
    elif count and sum(p["count"] for p in active) < count:
        findings.add(
            "incompatible", "network.ports", "port_layout", "Too few active Ethernet RDMA ports."
        )
    elif (
        count
        and speed
        and sum(
            p["count"]
            for p in active
            if p["observedMbps"] is None or p["observedMbps"] >= speed * 1000
        )
        < count
    ):
        findings.add(
            "compatible_with_warnings",
            "network.speed",
            "network_speed_below_reference",
            "Not enough observed ports reach the reference rate; verify actual throughput.",
        )
    if network.get("gpudirect") == "required":
        findings.add(
            "indeterminate",
            "network.gpudirect",
            "missing_evidence",
            "Review registration-specific GPUDirect evidence.",
        )


def _hardware(entry, candidate, findings, replay_ports=None, effective=None):
    facts = entry["hardware"]["data"]
    gpu = facts["accelerators"]
    hardware = candidate["hardware"]
    floor = candidate["nodeFloor"]
    approval = candidate["localApproval"]
    model = f"{gpu['vendor']}-{gpu['model']}".lower()
    product = hardware["product"].lower()
    variant = approval["formFactor"]
    findings.require(
        product in (model, model + "-" + variant.lower()),
        "accelerator.model",
        "accelerator_variant",
        "GPU model differs.",
    )
    if not gpu.get("form_factor"):
        findings.add(
            "indeterminate",
            "accelerator.variant",
            "missing_evidence",
            "Missing reference form factor.",
        )
    else:
        findings.require(
            gpu["form_factor"].upper() == variant,
            "accelerator.variant",
            "accelerator_variant",
            "GPU form factor differs.",
        )
    findings.require(
        hardware["gpusPerNode"] == gpu["count_per_node"],
        "gpusPerNode",
        "gpus_per_node",
        "Whole-node GPU count differs.",
    )
    if not gpu.get("intra_node_interconnect"):
        findings.add(
            "indeterminate",
            "accelerator.interconnect",
            "missing_evidence",
            "Reference interconnect is unknown.",
        )
    elif gpu["intra_node_interconnect"] != "nvlink":
        findings.add(
            "unsupported",
            "accelerator.interconnect",
            "unsupported_interconnect",
            "Only NVLink reference profiles are supported.",
        )
    elif len(hardware["domainSizes"]) != 1:
        findings.add(
            "unsupported",
            "domainSizes",
            "untested_nvlink_domains",
            "Split NVLink domains cannot be assumed to form one TP group.",
        )
    host = facts.get("host", {})
    arch = host.get("cpu_architecture")
    if arch:
        expected = {"x86_64": "amd64", "aarch64": "arm64"}.get(arch, arch)
        findings.require(
            expected == hardware["architecture"],
            "architecture",
            "architecture",
            "CPU architecture differs.",
        )
    if "memory_min_gib" in host:
        if type(host["memory_min_gib"]) not in (int, float) or host["memory_min_gib"] <= 0:
            raise ValueError("Invalid host memory minimum")
        available = min(
            (
                r["nodeFloor"]["allocatableBytes"]
                for r in (effective or {}).values()
                if r["nodeFloor"]
            ),
            default=floor["allocatableBytes"],
        )
        findings.require(
            host["memory_min_gib"] * 2**30 <= available,
            "host.memory_min_gib",
            "insufficient_memory",
            "Host memory is below the reference minimum.",
        )
    if entry["scope"] == "multi-node":
        findings.require(
            candidate["nodes"] >= 2,
            "nodes",
            "insufficient_nodes",
            "Distributed recipes need at least two distinct nodes.",
        )
        _network(facts.get("network", {}), hardware, findings, replay_ports)
    elif facts.get("network", {}).get("required"):
        findings.add(
            "unsupported",
            "network",
            "unsupported_reference_network",
            "Unexpected single-node network requirement.",
        )


def _mapped_network(entry, candidate, project, findings, replay_ports):
    net = candidate.get("approvedNetwork")
    if not net or not project:
        findings.add(
            "indeterminate",
            "network",
            "missing_binding",
            "Select a project with an approved network mapping.",
        )
        return
    if candidate["networkProject"] != project:
        findings.add(
            "indeterminate",
            "network.project",
            "project_mismatch",
            "The approved network mapping belongs to a different project.",
        )
        return
    reference = entry["hardware"]["data"]["network"]
    count = reference.get("ports_per_node", replay_ports)
    if count and len(net.ports) != count:
        findings.add(
            "incompatible",
            "network.ports",
            "port_layout",
            "The approved mapping does not expose the exact participating port count.",
        )
    if net.mode == "shared" and not net.exclusivePorts:
        findings.add(
            "compatible_with_warnings",
            "network.exclusivePorts",
            "external_nic_coordination",
            SHARED_NIC_ADVISORY,
        )
    speed = reference.get("link_speed_gbps")
    if any(p.observedMbps is None for p in net.ports):
        findings.add(
            "compatible_with_warnings",
            "network.speed",
            "network_speed_unknown",
            "A participating port has no observed rate.",
        )
    if (
        speed
        and any(p.observedMbps and p.observedMbps < speed * 1000 for p in net.ports)
        and not any(r["code"] == "network_speed_below_reference" for _, r in findings.rows)
    ):
        findings.add(
            "compatible_with_warnings",
            "network.speed",
            "network_speed_below_reference",
            "At least one approved port reports a lower rate than the reference.",
        )


def _artifact(entry, candidate, manifest, findings, project, replay_ports, roles, effective):
    if entry["identity"][2] != "rhoai":
        findings.add(
            "unsupported",
            "artifact",
            "unsupported_artifact",
            "No manifest adapter for this runtime. Hardware profile was evaluated separately.",
        )
        return
    validate_layout(entry, manifest)
    spec = manifest["spec"]
    if not manifest["metadata"].get("name") or not spec.get("model"):
        raise ValueError("Missing serving identity")
    floor = candidate["nodeFloor"]
    network = candidate.get("approvedNetwork")
    composite = entry["scope"] == "multi-node" and network and network.mode == "composite"
    if not composite and "devicePlugin" not in candidate["allocations"]:
        findings.add(
            "indeterminate",
            "gpuResource",
            "missing_binding",
            "Verify a supported GPU allocation mapping.",
        )
    if "review_scheduling_taints" in candidate["review"]:
        findings.add(
            "compatible_with_warnings",
            "scheduling",
            "review_scheduling_taints",
            "Check tolerations against current node taints.",
        )
    if MULTUS in manifest["metadata"].get("annotations", {}) or MULTUS in spec.get(
        "annotations", {}
    ):
        findings.add(
            "unsupported",
            "network",
            "duplicate_writer",
            "Existing Multus selections require review.",
        )
    distributed = entry["scope"] == "multi-node"
    if distributed:
        _mapped_network(entry, candidate, project, findings, replay_ports)
    for key, role in roles:
        capacity = effective.get(role, {}).get("nodeFloor") or floor
        match_pod(
            spec[key],
            key,
            role,
            capacity["allocatableMilliCPU"],
            capacity["allocatableBytes"],
            findings,
        )


def _entry_result(entry, candidate, installed, placement, project=None, replay_ports=None):
    findings = Findings()
    effective = {}
    hardware = "indeterminate"
    try:
        if entry.get("blocked"):
            raise InventoryError("blocked_entry")
        body, _ = verified_entry(entry)
        roles = (
            [("template", "leader"), ("worker", "worker")]
            if entry["scope"] == "multi-node"
            else [("template", "aggregate")]
        )
        manifest = load_yaml(body) if entry["identity"][2] == "rhoai" else None
        # Only RHOAI has a supported role layout. For other platforms we
        # can still evaluate a common selector against the hardware pool.
        spec = manifest["spec"] if manifest else {key: {} for key, _ in roles}
        if all(key in spec for key, _ in roles):
            effective = placement.resolve(spec, roles, candidate["selector"], findings)
        _hardware(entry, candidate, findings, replay_ports, effective)
        hardware = findings.result(candidate["classId"], candidate["revision"])["decision"]
        _artifact(entry, candidate, manifest, findings, project, replay_ports, roles, effective)
    except InventoryError as exc:
        findings.add(
            "unsupported",
            "spec",
            str(exc),
            "Playbooks blocks this entry."
            if str(exc) == "blocked_entry"
            else "Unsupported source layout or device allocation.",
        )
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, OverflowError):
        findings.add(
            "indeterminate",
            "source",
            "invalid_catalog_entry",
            "Verify the artifact, hardware profile and their digests.",
        )
    platform = platform_fit(entry["identity"], installed, findings)
    result = findings.result(candidate["classId"], candidate["revision"])
    response = dict(
        entryId=entry["id"],
        identity=entry["identity"],
        hardwareDecision=hardware,
        platformStatus=platform,
        decision=result["decision"],
        reasons=result["reasons"],
    )
    if effective:
        response.update(placement=effective, placementRevision=digest(effective))
    return response


def match_catalog(
    catalog,
    reader,
    store,
    snapshots=(),
    *,
    node_selector=None,
    role_selectors=None,
    required_affinity=None,
    role_affinities=None,
):
    """Refresh approval state once for the entire catalog, never once per recipe."""
    placement = Placement(reader, node_selector, role_selectors, required_affinity, role_affinities)
    return _screen(
        catalog,
        reader,
        review_classes(reader, store, snapshots, placement=placement),
        placement=placement,
    )


def _screen(catalog, reader, report, *, placement, project=None):
    entries = catalog["entries"]
    if (
        not isinstance(entries, list)
        or any(
            not isinstance(e, dict)
            or not isinstance(e.get("id"), str)
            or not e["id"]
            or not isinstance(e.get("identity"), list)
            or len(e["identity"]) != 4
            or not all(isinstance(x, str) and x for x in e["identity"])
            for e in entries
        )
        or len({e["id"] for e in entries}) != len(entries)
        or len({tuple(e["identity"]) for e in entries}) != len(entries)
    ):
        raise ValueError("Expected unique catalog entry identifiers")
    installed = (
        (report["rhoai"] if reader is None else discover_rhoai(reader))
        if any(e["identity"][2] == "rhoai" for e in entries)
        else {"state": "not_applicable"}
    )
    classes = []
    for candidate in report["classes"]:
        approval = candidate["localApproval"]
        row = dict(
            classId=candidate["classId"],
            revision=candidate["revision"],
            approvalState=approval["state"],
        )
        if "nodeType" in candidate:
            row["nodeType"] = candidate["nodeType"]
        if approval["state"] == "approved" and not candidate["approvalBlockers"]:
            results = [_entry_result(e, candidate, installed, placement, project) for e in entries]
            # Keep the full report in catalog order; rank the suggested subset independently.
            suggestions = [
                r["entryId"]
                for status in ("exact", "older")
                for r in results
                if r["platformStatus"] == status
                and r["decision"] in ("compatible", "compatible_with_warnings")
            ]
            counts = Counter(r["decision"] for r in results)
            row.update(
                decisionId=approval["decisionId"],
                entries=results,
                suggestedEntryIds=suggestions,
                counts={decision: counts[decision] for decision in ORDER},
            )
        classes.append(row)
    return dict(
        apiVersion=VERSION,
        kind="CatalogHardwareMatches",
        reviewOnly=True,
        catalogDigest=digest(catalog),
        entryCount=len(entries),
        rhoai=installed,
        providerErrors=report["providerErrors"],
        classes=classes,
    )


def render_candidate(
    catalog,
    reader,
    candidate,
    *,
    recipe,
    project,
    replay_ports,
    publication,
    placement,
    expected_placement=None,
):
    """Bind a pinned platform artifact only to the publisher's selected allocation."""
    name = candidate["nodeType"]
    selection = Selection(recipe=recipe, project=project, nodeType=name, replayPorts=replay_ports)
    matches = [
        entry for entry in catalog["entries"] if entry["identity"][1:] == [recipe, "rhoai", "3.6"]
    ]
    if len(matches) != 1:
        raise InventoryError("expected_one_rhoai_3.6_artifact")
    entry = matches[0]
    installed = discover_rhoai(reader)
    screen = _entry_result(entry, candidate, installed, placement, project, replay_ports)
    if expected_placement is not None and screen.get("placementRevision") != expected_placement:
        raise InventoryError("placement_revision_changed")
    pins = dict(
        publication=publication,
        binding=candidate["localApproval"]["decisionId"],
        catalog=digest(catalog),
        platform=digest(installed),
    )
    if "placementRevision" in screen:
        pins["placement"] = screen["placementRevision"]
    if screen["platformStatus"] == "older":
        screen["decision"] = "unsupported"
        screen["reasons"].append(
            dict(
                role="all",
                field="platform",
                code="exact_platform_required",
                severity="error",
                message="Cross-version rendering is not qualified.",
            )
        )
    if screen["decision"] not in ("compatible", "compatible_with_warnings"):
        return dict(
            apiVersion=VERSION,
            kind="ManifestAdaptationResult",
            inputs=pins,
            compatibility=dict(
                apiVersion=VERSION,
                kind="CompatibilityResult",
                nodeType=name,
                evaluatedRevision=digest([POLICY, pins, entry["id"], project, replay_ports]),
                decision=screen["decision"],
                reasons=screen["reasons"],
                placement=screen.get("placement", {}),
                conflicts=[],
            ),
        )
    _, source = _source(catalog, selection)
    hardware = candidate["hardware"]
    network = candidate["approvedNetwork"] if entry["scope"] == "multi-node" else None
    site = dict(
        project=project,
        nodeType=name,
        nodeSelector=candidate["selector"],
        nodes=candidate["nodes"],
        dedicated=True,
        gpusPerNode=hardware["gpusPerNode"],
        domainSizes=hardware["domainSizes"],
        accelerator=source["accelerator"],
        gpuResource=PAIR
        if network and network.mode == "composite"
        else candidate["allocations"]["devicePlugin"]["resource"],
        network=network,
        **candidate["nodeFloor"],
    )
    binding = StaticBinding(apiVersion=VERSION, kind="StaticBinding", source=source, site=site)
    body, _ = _resolve(entry, binding)
    result = _adapt(body, binding.model_dump(exclude_none=True), placement)
    result["inputs"].update(pins)
    result["strategy"] = f"{network.mode}-roce" if network else "standard-gpu"
    compatibility = result["compatibility"]
    compatibility["evaluatedRevision"] = digest({"policy": POLICY, **result["inputs"]})
    for reason in screen["reasons"]:
        if reason["code"] not in {r["code"] for r in compatibility["reasons"]}:
            compatibility["reasons"].append(reason)
    if compatibility["decision"] == "compatible" and compatibility["reasons"]:
        compatibility["decision"] = "compatible_with_warnings"
    return result
