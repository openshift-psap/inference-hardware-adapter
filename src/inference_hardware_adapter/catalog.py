"""Screen Playbooks entries against locally approved hardware, without rendering."""

from collections import Counter

from .class_review import review_classes
from .core import Findings, MULTUS, ORDER, digest, match_pod
from .discovery import source_layout
from .documents import VERSION
from .inventory import InventoryError
from .playbooks import verified_entry
from .platforms import discover_rhoai, platform_fit


def _network(network, hardware, findings):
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
    if count is None or speed is None:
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


def _hardware(entry, candidate, findings):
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
        findings.require(
            host["memory_min_gib"] * 2**30 <= floor["allocatableBytes"],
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
        _network(facts.get("network", {}), hardware, findings)
    elif facts.get("network", {}).get("required"):
        findings.add(
            "unsupported",
            "network",
            "unsupported_reference_network",
            "Unexpected single-node network requirement.",
        )


def _artifact(entry, candidate, body, findings):
    if entry["identity"][2] != "rhoai":
        findings.add(
            "unsupported",
            "artifact",
            "unsupported_artifact",
            "No manifest adapter for this runtime. Hardware profile was evaluated separately.",
        )
        return
    manifest, _ = source_layout(entry, body)
    spec = manifest["spec"]
    if not manifest["metadata"].get("name") or not spec.get("model"):
        raise ValueError("Missing serving identity")
    floor = candidate["nodeFloor"]
    if "devicePlugin" not in candidate["allocations"]:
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
        findings.add(
            "indeterminate",
            "network",
            "missing_binding",
            "Verify the fabric, ownership, resource allocation and project NADs in a site binding.",
        )
    roles = (
        [("template", "leader"), ("worker", "worker")]
        if distributed
        else [("template", "aggregate")]
    )
    for key, role in roles:
        match_pod(
            spec[key],
            key,
            role,
            candidate["selector"],
            floor["allocatableMilliCPU"],
            floor["allocatableBytes"],
            findings,
        )


def _entry_result(entry, candidate, installed):
    findings = Findings()
    hardware = "indeterminate"
    try:
        if entry.get("blocked"):
            raise InventoryError("blocked_entry")
        body, _ = verified_entry(entry)
        _hardware(entry, candidate, findings)
        hardware = findings.result(candidate["classId"], candidate["revision"])["decision"]
        _artifact(entry, candidate, body, findings)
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
    return dict(
        entryId=entry["id"],
        identity=entry["identity"],
        hardwareDecision=hardware,
        platformStatus=platform,
        decision=result["decision"],
        reasons=result["reasons"],
    )


def match_catalog(catalog, reader, store, snapshots=()):
    """Refresh approval state once for the entire catalog, never once per recipe."""
    return _screen(catalog, reader, review_classes(reader, store, snapshots))


def _screen(catalog, reader, report):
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
        discover_rhoai(reader)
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
            results = [_entry_result(e, candidate, installed) for e in entries]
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
