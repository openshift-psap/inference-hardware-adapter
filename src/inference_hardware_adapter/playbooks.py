"""Build an offline review index from the Playbooks catalog, never from the cluster."""

import hashlib
import json

from .core import adapt, digest
from .documents import VERSION, StaticBinding, load_yaml


def verified_entry(entry):
    """Verify the two independently pinned inputs before evaluating an entry."""
    if entry["blocked"] or len(entry["artifacts"]) != 1:
        raise ValueError("Expected one unblocked platform artifact")
    artifact = entry["artifacts"][0]
    body = artifact["body"].encode()
    if digest(body) != "sha256:" + artifact["sha256"]:
        raise ValueError("Playbooks artifact changed")

    facts = entry["hardware"]["data"]
    # Use Playbooks' canonical serialization for its profile signature.
    encoded = json.dumps(facts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    signature = hashlib.sha256(encoded.encode()).hexdigest()
    if entry["compatibility_signature"]["hardware_sha256"] != signature:
        raise ValueError("Playbooks hardware profile changed")
    return body, signature


def _resolve(entry, binding):
    """Match exported content, not HEAD: a newer checkout may carry identical inputs."""
    source = binding.source
    body, signature = verified_entry(entry)
    if source.artifactDigest != digest(body):
        raise ValueError("Playbooks artifact changed")
    if source.hardwareDigest != "sha256:" + signature:
        raise ValueError("Playbooks hardware profile changed")
    facts = entry["hardware"]["data"]
    gpu = facts["accelerators"]
    expected = source.accelerator
    if (gpu["vendor"], gpu["model"], gpu["form_factor"], gpu["intra_node_interconnect"]) != (
        expected.vendor,
        expected.model,
        expected.variant,
        expected.interconnect,
    ) or gpu["count_per_node"] != load_yaml(body)["spec"]["parallelism"]["tensor"]:
        raise ValueError("Source hardware does not match Playbooks")

    network = facts.get("network", {})
    req = source.network
    if entry["scope"] == "multi-node":
        if network.get("gpudirect", "unconstrained") != req.gpudirect:
            raise ValueError("Source GPUDirect requirement does not match Playbooks")
        if network.get("inter_node_transport") != req.transport or network.get("rdma") is not True:
            raise ValueError("Source transport does not match Playbooks")
        if "ports_per_node" in network and network["ports_per_node"] != req.portsPerNode:
            raise ValueError("Source port count does not match Playbooks")
        if "ports_per_node" not in network and not req.manualReplay:
            raise ValueError("Missing Playbooks port count")
        rate = network.get("link_speed_gbps")
        if (None if rate is None else rate * 1000) != req.referenceMbps:
            raise ValueError("Source speed does not match Playbooks")
    elif entry["scope"] != "single-node" or req.transport != "none" or network.get("required"):
        raise ValueError("Unsupported Playbooks network requirements")
    return body, signature


def build_reviews(
    catalog: dict,
    profiles: list[dict],
    *,
    reader=None,
    approved=(),
    store=None,
    node_selector=None,
    role_selectors=None,
    required_affinity=None,
    role_affinities=None,
) -> dict:
    """Resolve trusted bindings to read-only previews for selected RHOAI 3.6 entries."""
    entries = {}
    for profile in profiles:
        binding = StaticBinding.model_validate(profile)
        matches = [
            entry
            for entry in catalog["entries"]
            if entry["identity"][1:] == [binding.source.recipe, "rhoai", "3.6"]
        ]
        if len(matches) != 1:
            raise ValueError("Expected one matching RHOAI 3.6 entry per recipe")
        entry = matches[0]
        body, hardware = _resolve(entry, binding)
        key = entry["id"]
        source = digest(profile["source"])
        data = entries.setdefault(
            key,
            {
                "entryId": key,
                "artifact": entry["artifacts"][0]["sha256"],
                "hardware": hardware,
                "source": source,
                "reviews": {},
                "catalog": {"apiVersion": VERSION, "kind": "NodeTypeCatalog", "nodeTypes": []},
            },
        )
        name = binding.site.nodeType
        if data["source"] != source or name in data["reviews"]:
            raise ValueError("Conflicting source or duplicate hardware class")
        data["catalog"]["nodeTypes"].append(
            {"name": name, "nodeSelector": binding.site.nodeSelector}
        )
        pins = store.revisions(profile, approved) if store else approved
        data["reviews"][name] = adapt(
            body,
            profile,
            reader=reader,
            approved=pins,
            node_selector=node_selector,
            role_selectors=role_selectors,
            required_affinity=required_affinity,
            role_affinities=role_affinities,
        )

    for data in entries.values():
        classes = data["catalog"]["nodeTypes"]
        classes.sort(key=lambda item: item["name"])
        revision = digest(classes)
        data["catalog"]["metadata"] = {"revision": revision}
        for item in classes:
            result = data["reviews"][item["name"]]
            pins = result["inputs"]
            pins.update(source=data["source"], catalog=revision)
            pins["class"] = digest(item)
            if "manifest" in result:
                pins["dependencies"] = digest(pins)
    return {
        "apiVersion": VERSION,
        "kind": "PlaybooksPreview",
        "evidence": "kubernetes" if reader is not None else "static",
        "entries": entries,
    }
