"""Discover review-only hardware classes without a recipe or project."""

from collections import Counter, defaultdict
import re

from .core import digest
from .discovery import GPU, INSTANCE, PRODUCT
from .documents import VERSION
from .infrastructure import cluster_provider, describe_infrastructure, node_provider
from .inventory import InventoryError, list_objects, node_facts, shared_pools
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
        signature = digest([shape, offers])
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
        groups[signature].append((facts, shape, offers, issues, evidence))
    classes = []
    for signature, group in sorted(groups.items()):
        _, shape, offers, _, _ = group[0]
        members = [r[0] for r in group]
        membership[signature] = [
            dict(by_uid[m["uid"]], compositePairs=sorted(pairs[0].get(names[m["uid"]], [])))
            for m in members
            if m["uid"] in by_uid
        ]
        issues = set().union(*(r[3] for r in group))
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
        infrastructure, evidence = describe_infrastructure(
            platform, {provider_ids[m["uid"]] for m in members}, shape
        )
        classes.append(
            dict(
                classId=signature,
                revision=digest([signature, sorted(r[4] for r in group), sorted(issues), errors]),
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
