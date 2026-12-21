"""Discover review-only hardware classes without a recipe or project."""

from collections import Counter, defaultdict
import re
from typing import NamedTuple

from .core import digest
from .discovery import GPU, INSTANCE, PRODUCT
from .documents import VERSION
from .infrastructure import cluster_provider, describe_infrastructure, node_provider
from .inventory import InventoryError, list_objects, node_facts, pci_address, shared_pools
from .offers import SLICES, STATES, composite_offer, composite_pools, sriov_offer
from .snapshots import _domains, index_snapshots


def _shape(facts, snapshot, issues):
    product = facts["product"]
    # A generic H200 label does not prove a particular form factor.
    variant = re.search(r"-(SXM[0-9]*|PCIE)(?:-|$)", product, re.I)
    if not variant:
        issues.add("confirm_form_factor")
    shape = dict(
        product=product,
        formFactor=variant[1].upper() if variant else None,
        gpusPerNode=facts["count"],
        architecture=facts["arch"],
        instanceType=facts["instanceType"],
        scope=None,
        domainSizes=None,
        nvlinkPeers=None,
        rdmaPorts=None,
    )
    if not snapshot:
        issues.add("missing_snapshot")
        return shape
    shape["scope"] = snapshot["scope"]
    try:
        shape["domainSizes"] = _domains(snapshot["gpus"], facts["count"], product)
        shape["nvlinkPeers"] = dict(
            sorted(
                Counter(
                    link
                    for gpu in snapshot["gpus"]
                    for link in gpu.get("peers", {}).values()
                    if link.startswith("NV")
                ).items()
            )
        )
    except InventoryError as exc:
        if str(exc) not in (
            "snapshot_incomplete_peers",
            "snapshot_unknown_peer_link",
            "snapshot_ambiguous_domains",
        ):
            raise
        issues.add(str(exc))
    rates = Counter()
    if not snapshot["ports"]:
        issues.add("no_observed_rdma_ports")
    for port in snapshot["ports"]:
        layer = port.get("layer")
        state = port.get("state")
        rate = port.get("rateMbps")
        if type(rate) is not int or rate <= 0:
            rate = None
            issues.add("unknown_port_rate")
        if state != "ACTIVE" or layer not in ("Ethernet", "InfiniBand"):
            issues.add("review_port_state")
        rates[layer, state, rate] += 1
    shape["rdmaPorts"] = [
        dict(layer=k[0], state=k[1], observedMbps=k[2], count=n)
        for k, n in sorted(rates.items(), key=lambda x: str(x[0]))
    ]
    return shape


def _providers(reader):
    errors = {}

    def optional(name, read, empty):
        try:
            return read()
        except InventoryError as exc:
            errors[name] = str(exc)
            return empty

    pools = optional("shared", lambda: shared_pools(reader), {})
    states = optional("sriov", lambda: list_objects(reader, STATES), [])
    pairs = optional("composite", lambda: composite_pools(list_objects(reader, SLICES)), ({}, {}))
    return pools, states, pairs, errors


def _offers(node, facts, snapshot, providers, issues):
    pools, states, pairs, _ = providers
    name = node["metadata"]["name"]
    alloc = node["status"]["allocatable"]
    offers = {}
    if facts["gpuUnits"] == facts["count"]:
        offers["devicePlugin"] = {"resource": GPU, "units": facts["gpuUnits"]}
        shared = {key: int(alloc[key]) for key in sorted(pools) if int(alloc.get(key, 0)) > 0}
        if shared:
            offers["shared"] = {"unitsByResource": shared, "wholeNodeOnly": True}
            issues.add("confirm_shared_units")
        sriov = sriov_offer(states, name, alloc, issues)
        if sriov:
            if set(sriov["vfUnitsByResource"]) & set(pools):
                issues.add("conflicting_resource_semantics")
                offers.pop("shared", None)
            else:
                offers["sriov"] = sriov
                issues.add("confirm_vf_port_coverage")
    elif facts["gpuUnits"]:
        issues.add("gpu_allocatable_mismatch")
    composite = composite_offer(pairs, name, snapshot, issues)
    if composite and composite["pairs"] > facts["count"]:
        issues.add("composite_exceeds_gpu_count")
    elif composite:
        offers["composite"] = composite
        issues.add("confirm_composite_allocation_and_locality")
        if "devicePlugin" in offers:
            issues.add("confirm_allocator_coordination")
    if set(offers) - {"devicePlugin"}:
        issues.add("confirm_fabric_and_attachments")
    if not offers:
        issues.add("no_verified_allocator")
    return offers


def _snapshot_pin(snapshot):
    if not snapshot:
        return None
    return digest(
        {
            **{
                k: snapshot.get(k) for k in ("scope", "collectorVersion", "collectorImage", "stack")
            },
            **{k: sorted(snapshot[k], key=digest) for k in ("gpus", "ports")},
        }
    )


def _gpu_pin(snapshot):
    """Keep GPU identity, topology and driver evidence independent of NIC rollout."""
    if not snapshot:
        return None
    stack = snapshot.get("stack") or {}
    return digest(
        [
            snapshot["scope"],
            snapshot.get("collectorVersion"),
            snapshot.get("collectorImage"),
            sorted(snapshot["gpus"], key=digest),
            stack.get("kernel"),
            stack.get("nvidiaFlavor"),
            (stack.get("modules") or {}).get("nvidia"),
        ]
    )


def composite_pin(snapshots):
    """Bind the endpoint association, not unrelated device-plugin offers."""
    evidence = []
    for row in snapshots:
        nics = {nic for _, nic in row["compositePairs"]}
        ports = [p for p in row["ports"] if pci_address(p.get("bdf")) in nics]
        evidence.append(
            digest(
                [row["nodeUID"], row["compositePairs"], sorted(ports, key=digest), row.get("stack")]
            )
        )
    return digest(sorted(evidence))


class _Member(NamedTuple):
    facts: dict
    shape: dict
    offers: dict
    issues: set[str]
    legacy_pin: str
    gpu_pin: str


def _common_offers(group, issues):
    """Never project one worker's allocation offer onto its peers."""
    offers = [r.offers for r in group]
    common = {}
    for key in sorted(set().union(*offers)):
        if all(o.get(key) == offers[0].get(key) for o in offers):
            common[key] = offers[0][key]
        else:
            issues.add(f"mixed_{key}_offers")
            if key == "shared":
                pools = [o.get(key, {}).get("unitsByResource", {}) for o in offers]
                units = {
                    k: min(p[k] for p in pools)
                    for k in sorted(pools[0])
                    if all(k in p for p in pools)
                }
                if units:
                    common[key] = dict(unitsByResource=units, wholeNodeOnly=True)
    return common


def discover_classes(reader, snapshots=()):
    """Return the same JSON-compatible candidate report to CLI and HTTP callers."""
    return _discover_classes(reader, snapshots)[0]


def _discover_classes(reader, snapshots, *, retain_retired=False, placement=None):
    """Return private membership separately; never expose it in the candidate report."""
    membership = {}
    nodes = list_objects(reader, "/api/v1/nodes", labelSelector=PRODUCT)
    names = {n["metadata"]["uid"]: n["metadata"]["name"] for n in nodes}
    by_uid = index_snapshots(snapshots)
    identities = {node["metadata"]["uid"] for node in nodes}
    retired = by_uid.keys() - identities
    if len(identities) != len(nodes) or (retired and not retain_retired):
        raise InventoryError("snapshot_membership_changed")
    providers = _providers(reader)
    platform = cluster_provider(reader)
    provider_ids = {n["metadata"]["uid"]: node_provider(n) for n in nodes}
    pools, states, pairs, errors = providers
    groups = defaultdict(list)
    skipped = Counter()
    if retired:
        skipped["retired_snapshots"] = len(retired)
    for node in nodes:
        meta = node["metadata"]
        facts = node_facts(node, {}, GPU)
        if (
            facts["dedicated"] is not True
            or not facts["product"]
            or not facts["count"]
            or facts["count"] < 1
        ):
            skipped["unconfirmed_or_shared_gpu"] += 1
            continue
        snap = by_uid.get(facts["uid"])
        issues = set()
        shape = _shape(facts, snap, issues)
        offers = _offers(node, facts, snap, providers, issues)
        # A class describes GPUs. Whether the device plugin or a driver can
        # allocate them is checked separately against the approved binding.
        signature = digest(["gpu-v1", {k: v for k, v in shape.items() if k != "rdmaPorts"}])
        name = meta["name"]
        state = sorted(
            digest([pf.get("pciAddress"), sorted(pf.get("vfGroups", []), key=digest)])
            for r in states
            if r["metadata"]["name"] == name
            for pf in r.get("spec", {}).get("interfaces", [])
        )
        taints = sorted(
            (t["key"], t.get("value", ""), t["effect"])
            for t in node.get("spec", {}).get("taints", [])
            if t["effect"] in ("NoSchedule", "NoExecute")
        )
        if taints:
            issues.add("review_scheduling_taints")
        evidence = digest(
            [
                facts,
                sorted(pairs[0].get(name, [])),
                state,
                {k: pools[k] for k in offers.get("shared", {}).get("unitsByResource", {})},
                _snapshot_pin(snap),
                taints,
            ]
        )
        gpu_evidence = digest([facts, _gpu_pin(snap), taints])
        groups[signature].append(_Member(facts, shape, offers, issues, evidence, gpu_evidence))
    classes = []
    for signature, group in sorted(groups.items()):
        shape = group[0].shape.copy()
        members = [r.facts for r in group]
        membership[signature] = [
            dict(
                by_uid[m["uid"]],
                compositePairs=sorted(pairs[0].get(names[m["uid"]], [])),
                sharedPools=pools,
            )
            for m in members
            if m["uid"] in by_uid
        ]
        issues = set().union(*(r.issues for r in group))
        selector = {PRODUCT: shape["product"], "nvidia.com/gpu.count": str(shape["gpusPerNode"])}
        if shape["instanceType"]:
            selector[INSTANCE] = shape["instanceType"]
        selected = {
            n["metadata"]["uid"]
            for n in nodes
            if all(n["metadata"]["labels"].get(k) == v for k, v in selector.items())
        }
        if selected != {m["uid"] for m in members}:
            selector = None
            issues.add("selector_not_exclusive")
        if placement is not None:
            placement.register(selector, members)
        if not all(m["ready"] for m in members):
            issues.add("member_not_ready")
        # Exact Alpha 5 pins remain readable only while their original
        # evidence is intact. Never infer a predecessor from a selector.
        legacy = {}
        old_ids = {digest([r.shape, r.offers]) for r in group}
        if len(old_ids) == 1:
            old_id = old_ids.pop()
            legacy = dict(
                legacyClassId=old_id,
                legacyRevision=digest(
                    [old_id, sorted(r.legacy_pin for r in group), sorted(issues), errors]
                ),
            )
        offers = _common_offers(group, issues)
        if any(r.shape["rdmaPorts"] != shape["rdmaPorts"] for r in group):
            shape["rdmaPorts"] = None
            issues.add("mixed_rdma_ports")
        revision = digest([signature, sorted(r.gpu_pin for r in group)])
        if "devicePlugin" not in offers:
            # A composite-only local approval depends on the pair evidence.
            revision = digest(
                [revision, offers.get("composite"), composite_pin(membership[signature])]
            )
        infrastructure, evidence = describe_infrastructure(
            platform, {provider_ids[m["uid"]] for m in members}, shape
        )
        classes.append(
            dict(
                classId=signature,
                revision=revision,
                **legacy,
                nodes=len(group),
                readyNodes=sum(m["ready"] for m in members),
                selector=selector,
                hardware=shape,
                infrastructure=infrastructure,
                infrastructureEvidence=evidence,
                allocations=offers,
                nodeFloor={
                    key: min(m[key] for m in members)
                    for key in ("allocatableMilliCPU", "allocatableBytes")
                },
                review=sorted(issues),
            )
        )
    return dict(
        apiVersion=VERSION,
        kind="HardwareClassCandidates",
        reviewOnly=True,
        providerErrors=errors,
        skipped=dict(skipped),
        classes=classes,
    ), membership
