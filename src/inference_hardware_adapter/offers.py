"""Read allocation offers separately from physical capacity and pod attachments."""

from collections import Counter, defaultdict
import re

from .inventory import pci_address
from .locality import _path

PAIR = "composite.dra.io/gpu-nic-pair"
SLICES = "/apis/resource.k8s.io/v1/resourceslices"
STATES = "/apis/sriovnetwork.openshift.io/v1/sriovnetworknodestates"


def composite_pools(items):
    """Only use a complete latest generation of a node-local composite pool."""
    generations = defaultdict(lambda: defaultdict(list))
    for obj in items:
        spec = obj["spec"]
        if spec["driver"] == "composite.dra.io":
            pool = spec["pool"]
            generations[pool["name"]][pool["generation"]].append(obj)
    offers = defaultdict(list)
    problems = defaultdict(set)
    for generations_for_pool in generations.values():
        current = generations_for_pool[max(generations_for_pool)]
        nodes = {o["spec"].get("nodeName") for o in current}
        if (
            len(nodes) != 1
            or None in nodes
            or any(
                o["metadata"].get("deletionTimestamp")
                or o["spec"]["pool"]["resourceSliceCount"] != len(current)
                for o in current
            )
            or len({o["metadata"]["name"] for o in current}) != len(current)
        ):
            for node in nodes:
                problems[node].add("incomplete_composite_pool")
            continue
        node = next(iter(nodes))
        names = set()
        for obj in current:
            for device in obj["spec"].get("devices", []):
                attrs = device.get("attributes", {})
                if attrs.get("composite/compositionName", {}).get("string") != "gpu-nic-pair":
                    continue
                gpu = pci_address(attrs.get("gpu/pciBusID", {}).get("string"))
                nic = pci_address(attrs.get("nic/pciAddress", {}).get("string"))
                if (
                    device["name"] in names
                    or not gpu
                    or not nic
                    or gpu == nic
                    or attrs.get("nic/rdma", {}).get("bool") is not True
                ):
                    problems[node].add("invalid_composite_pair")
                    continue
                names.add(device["name"])
                offers[node].append((gpu, nic))
    return offers, problems


def composite_offer(pools, node, snapshot, issues):
    offers, problems = pools
    pairs = offers.get(node, [])
    if problems.get(node) or problems.get(None):
        issues.update(problems.get(node, ()))
        issues.update(problems.get(None, ()))
        return None
    if not pairs:
        return None
    if len({addr for pair in pairs for addr in pair}) != 2 * len(pairs):
        issues.add("overlapping_composite_pairs")
        return None
    offer = {"resource": PAIR, "pairs": len(pairs), "endpointMatch": None}
    if not snapshot:
        issues.add("unverified_composite_endpoints")
        return offer
    gpus = {pci_address(g["bdf"]): g for g in snapshot["gpus"]}
    nics = [pci_address(p.get("bdf")) for p in snapshot["ports"]]
    roots = Counter()
    for gpu, nic in pairs:
        if (
            gpu not in gpus
            or nics.count(nic) != 1
            or not any(
                pci_address(p.get("bdf")) == nic
                and p.get("state") == "ACTIVE"
                and p.get("layer") == "Ethernet"
                for p in snapshot["ports"]
            )
        ):
            issues.add("composite_endpoint_mismatch")
            return None
        left, right = _path(gpus[gpu]), _path(snapshot["ports"][nics.index(nic)])
        if not left or not right:
            roots["unknown"] += 1
        elif left[0] == right[0]:
            roots["shared"] += 1
        else:
            roots["different"] += 1
    offer["endpointMatch"] = True
    offer["visibleRoots"] = dict(sorted(roots.items()))
    return offer


def sriov_offer(states, name, alloc, issues):
    """Count only RDMA VF ranges that resolve to dedicated per-PF resource keys."""
    rows = [r for r in states if r["metadata"]["name"] == name]
    if not rows:
        return None
    if (
        len(rows) != 1
        or rows[0]["metadata"].get("deletionTimestamp")
        or rows[0].get("status", {}).get("syncStatus") != "Succeeded"
    ):
        issues.add("unverified_sriov_state")
        return None
    row = rows[0]
    observed = row["status"].get("interfaces", [])
    pools = {}
    seen = set()
    interfaces = row.get("spec", {}).get("interfaces", [])
    occurrences = Counter(g["resourceName"] for pf in interfaces for g in pf.get("vfGroups", []))
    for pf in interfaces:
        addr = pci_address(pf.get("pciAddress"))
        for group in pf.get("vfGroups", []):
            if group.get("isRdma") is not True:
                continue
            keys = [k for k in alloc if k.endswith("/" + group["resourceName"])]
            matches = [p for p in observed if pci_address(p.get("pciAddress")) == addr]
            bounds = re.fullmatch(r"(\d+)-(\d+)", group.get("vfRange", ""))
            if (
                not addr
                or addr in seen
                or len(matches) != 1
                or len(keys) != 1
                or occurrences[group["resourceName"]] != 1
                or keys[0] in (PAIR, "nvidia.com/gpu")
                or keys[0] in pools
                or not bounds
                or group.get("deviceType") != "netdevice"
            ):
                issues.add("ambiguous_sriov_mapping")
                return None
            start, end = map(int, bounds.groups())
            count = int(alloc[keys[0]])
            if not (0 < count <= end - start + 1 and end < matches[0].get("numVfs", 0)):
                issues.add("sriov_capacity_conflict")
                return None
            seen.add(addr)
            pools[keys[0]] = count
    if pools:
        return {
            "vfUnitsByResource": dict(sorted(pools.items())),
            "distinctPFs": len(pools),
            "allPfPodCapacity": min(pools.values()),
        }
    return None
