"""Import private, node-bound RHAII observations during candidate generation."""

from datetime import datetime
import re

from .core import digest
from .inventory import InventoryError, pci_address, snapshot_pin


def _domains(gpus, expected, model):
    if len(gpus) != expected:
        raise InventoryError("snapshot_gpu_count")
    ids = {gpu["uuid"] for gpu in gpus}
    addresses = {pci_address(gpu["bdf"]) for gpu in gpus}
    if (
        len(ids) != expected
        or len(addresses) != expected
        or None in addresses
        or not all(isinstance(uid, str) and uid.startswith("GPU-") for uid in ids)
    ):
        raise InventoryError("snapshot_gpu_identity")
    # An NVLink domain must be a complete clique, not merely a connected component.
    groups = set()
    for gpu in gpus:
        if gpu["model"].replace(" ", "-").lower() != model.lower():
            raise InventoryError("snapshot_product_conflict")
        peers = gpu.get("peers", {})
        if set(peers) != ids - {gpu["uuid"]}:
            raise InventoryError("snapshot_incomplete_peers")
        group = {gpu["uuid"]}
        for peer, link in peers.items():
            if re.fullmatch("NV[1-9][0-9]*", link):
                group.add(peer)
            elif link not in ("PIX", "PXB", "PHB", "NODE", "SYS"):
                raise InventoryError("snapshot_unknown_peer_link")
        groups.add(frozenset(group))
    sizes = sorted(map(len, groups), reverse=True)
    if sum(sizes) != expected:
        raise InventoryError("snapshot_ambiguous_domains")
    return sizes


def index_snapshots(snapshots):
    by_uid = {}
    for row in snapshots:
        if (
            row["apiVersion"] != "inventory.rhaii.io/v1alpha1"
            or row["kind"] != "NodeHardwareSnapshot"
            or row["scope"] not in ("guest", "physical-host")
            or not row.get("nodeUID")
            or row["nodeUID"] in by_uid
            or datetime.fromisoformat(row["observedAt"]).tzinfo is None
        ):
            raise InventoryError("invalid_snapshot_identity")
        by_uid[row["nodeUID"]] = row
    return by_uid


def enrich(site, facts, snapshots, devices, review=None):
    """Keep private identifiers out of the binding. Do not infer reachability or ownership."""
    by_uid = index_snapshots(snapshots)
    if set(by_uid) != {n["uid"] for n in facts}:
        raise InventoryError("snapshot_membership_changed")
    domains = []
    rates = {addr: [] for addr in devices}
    material = {}
    rows = []
    for node in facts:
        row = by_uid[node["uid"]]
        gpus = sorted(row["gpus"], key=lambda g: g["uuid"])
        if site["accelerator"]["interconnect"].lower() == "nvlink":
            domains.append(_domains(gpus, site["gpusPerNode"], node["product"]))
        selected = []
        participating = []
        for addr in devices:
            ports = [p for p in row["ports"] if pci_address(p.get("bdf")) == addr]
            if len(ports) != 1:
                raise InventoryError("snapshot_missing_or_ambiguous_port")
            port = ports[0]
            if port.get("state") != "ACTIVE" or port.get("layer") != "Ethernet":
                raise InventoryError("snapshot_inactive_or_non_ethernet_port")
            rate = port.get("rateMbps")
            if type(rate) is not int or rate <= 0:
                raise InventoryError("snapshot_unknown_rate")
            rates[addr].append(rate)
            selected.append([addr, port["number"], rate, port.get("parentPF")])
            participating.append(port)
        rows.append((row, participating))
        material[node["uid"]] = [row["scope"], row["collectorVersion"], gpus, sorted(selected)]
        if "collectorImage" in row:
            material[node["uid"]].append(row["collectorImage"])
        if review is not None and not row.get("stack"):
            raise InventoryError("gpudirect_missing_stack")
        if devices and "stack" in row:
            material[node["uid"]].extend(
                [
                    row["stack"],
                    sorted(
                        (
                            [
                                p["bdf"],
                                p.get("driver"),
                                p.get("verbsVisible"),
                                p.get("ancestry"),
                                p.get("acs"),
                            ]
                            for p in participating
                        ),
                        key=lambda p: p[0],
                    ),
                ]
            )
    if domains:
        if any(group != domains[0] for group in domains) or (
            site.get("domainSizes") and sorted(site["domainSizes"], reverse=True) != domains[0]
        ):
            raise InventoryError("snapshot_domain_conflict")
        site["domainSizes"] = domains[0]
    if devices:
        speeds = {devices[addr]: min(values) for addr, values in rates.items()}
        for port in site["network"]["ports"]:
            speed = speeds[port["nad"]]
            if port.get("observedMbps") and port["observedMbps"] != speed:
                raise InventoryError("snapshot_speed_conflict")
            port["observedMbps"] = speed
    pins = {"membership": snapshot_pin(facts, devices), "evidence": digest(material)}
    if devices and (review is not None or any("stack" in row for row, _ in rows)):
        from .gpudirect import apply_review

        apply_review(site["network"], rows, pins, review)
    return pins


def bind_measurements(document, pins, facts, devices):
    """Verify private endpoint identities and emit only local aliases into the profile."""
    if set(document) != {"snapshot", "samples"} or document["snapshot"] != pins:
        raise InventoryError("measurement_snapshot_mismatch")
    if not isinstance(document["samples"], list) or not document["samples"]:
        raise InventoryError("missing_measurements")
    aliases = {uid: f"node-{i}" for i, uid in enumerate(sorted(n["uid"] for n in facts))}
    result = []
    for row in document["samples"]:
        sample = dict(row)
        for side in ("source", "destination"):
            endpoint = sample.pop(side)
            if set(endpoint) != {"nodeUID", "bdf"} or endpoint["nodeUID"] not in aliases:
                raise InventoryError("measurement_node_mismatch")
            addr = pci_address(endpoint["bdf"])
            if addr not in devices:
                raise InventoryError("measurement_port_mismatch")
            sample[side + "Node"] = aliases[endpoint["nodeUID"]]
            sample[side + "Nad"] = devices[addr]
        result.append(sample)
    return sorted(result, key=digest)
