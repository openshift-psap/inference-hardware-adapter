"""Compare visible GPU–port paths in saved RHAII snapshots without choosing a pairing."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re

import yaml

from .inventory import pci_address


def _path(device):
    """Return a rooted path only when its final function matches the endpoint."""
    parts = device.get("ancestry")
    if not isinstance(parts, list) or len(parts) < 2:
        return ()
    root = parts[0]
    if not isinstance(root, str) or not re.fullmatch(r"pci[0-9a-f]{4}:[0-9a-f]{2}", root):
        return ()
    functions = [pci_address(part) for part in parts[1:]]
    if (
        None in functions
        or len(set(functions)) != len(functions)
        or functions[-1] != pci_address(device.get("bdf"))
        or not functions[0].startswith(root[3:] + ":")
        or any(part[:4] != root[3:7] for part in functions)
    ):
        return ()
    return (root, *functions)


def _pci_edge(left, right, bridges):
    if not left or not right or left[-1] == right[-1]:
        return {"sharedRoot": None}
    if left[0] != right[0]:
        return {"sharedRoot": False}
    result = {"sharedRoot": True}
    for depth, (a, b) in enumerate(zip(left[1:-1], right[1:-1]), start=1):
        if a != b:
            break
        result.update(
            commonBridge=bridges[a],
            gpuLinks=len(left) - depth - 1,
            portLinks=len(right) - depth - 1,
        )
    return result


def _acs(gpu, port, left, right):
    """Report redirect bits in the visible scope, never infer hidden host settings."""
    states = [
        device.get("acs", {}).get(bridge)
        for device, path in ((gpu, left), (port, right))
        for bridge in path[1:-1]
    ]
    if "redirect" in states:
        return "redirect"
    if len(left) >= 3 and len(right) >= 3 and all(s == "clear" for s in states):
        return "clear"
    return "unknown"


def _domain(device):
    value = device.get("numa")
    return value if type(value) is int and value >= 0 else None


def _numa_edge(gpu, port, domains):
    a, b = _domain(gpu), _domain(port)
    if a is None or b is None:
        return {"locality": "unknown"}
    result = {"locality": "same-numa" if a == b else "remote"}
    # Linux distance rows follow online node order; partial or sparse views
    # cannot safely be indexed by the raw NUMA ID.
    distances = domains.get(a, {}).get("distances", [])
    if (
        b in domains
        and sorted(domains) == list(range(len(domains)))
        and isinstance(distances, list)
        and len(distances) == len(domains)
        and all(type(d) is int and d > 0 for d in distances)
    ):
        result["distance"] = distances[b]
    return result


def node_locality(snapshot, *, summary=False):
    if (
        snapshot["apiVersion"] != "inventory.rhaii.io/v1alpha1"
        or snapshot["kind"] != "NodeHardwareSnapshot"
        or snapshot["scope"] not in ("guest", "physical-host")
        or not isinstance(snapshot["nodeUID"], str)
        or not snapshot["nodeUID"]
        or datetime.fromisoformat(snapshot["observedAt"]).tzinfo is None
    ):
        raise ValueError("Invalid snapshot identity")
    gpus, ports = snapshot["gpus"], snapshot["ports"]
    if not isinstance(gpus, list) or not isinstance(ports, list):
        raise ValueError("Invalid device lists")
    domains = {}
    for row in snapshot.get("numa", []):
        key = row["id"]
        if type(key) is not int or key < 0 or key in domains:
            raise ValueError("Invalid NUMA domain")
        domains[key] = row
    gpu_paths = [_path(g) for g in gpus]
    port_paths = [_path(p) for p in ports]
    identifiers = sorted({b for path in gpu_paths + port_paths for b in path[1:-1]})
    bridges = {b: f"bridge-{i}" for i, b in enumerate(identifiers)}
    edges = [
        dict(
            gpu=i,
            port=j,
            visibleAcs=_acs(gpu, port, gpu_paths[i], port_paths[j]),
            **_numa_edge(gpu, port, domains),
            **_pci_edge(gpu_paths[i], port_paths[j], bridges),
        )
        for i, gpu in enumerate(gpus)
        for j, port in enumerate(ports)
    ]
    result = {
        "scope": snapshot["scope"],
        "observedAt": snapshot["observedAt"],
        "counts": {
            "gpus": len(gpus),
            "ports": len(ports),
            "paths": len(edges),
            "sameNuma": sum(e["locality"] == "same-numa" for e in edges),
            "remoteNuma": sum(e["locality"] == "remote" for e in edges),
            "unknownNuma": sum(e["locality"] == "unknown" for e in edges),
            "sharedRoot": sum(e["sharedRoot"] is True for e in edges),
            "differentRoot": sum(e["sharedRoot"] is False for e in edges),
            "unknownRoot": sum(e["sharedRoot"] is None for e in edges),
            "commonBridge": sum("commonBridge" in e for e in edges),
            "acsRedirect": sum(e["visibleAcs"] == "redirect" for e in edges),
            "acsUnknown": sum(e["visibleAcs"] == "unknown" for e in edges),
        },
    }
    if not summary:
        result["numa"] = [
            {"id": i, "cpuList": row.get("cpuList")} for i, row in sorted(domains.items())
        ]
        result["gpus"] = [{"gpu": i, "numa": _domain(g)} for i, g in enumerate(gpus)]
        result["ports"] = [
            {"port": i, "numa": _domain(p), "state": p.get("state")} for i, p in enumerate(ports)
        ]
        result["paths"] = edges
    return result


def locality_cli(argv):
    parser = argparse.ArgumentParser(prog="adapter locality", description=__doc__)
    parser.add_argument(
        "--snapshot",
        type=Path,
        action="append",
        required=True,
        help="One private snapshot per node; repeat to compare",
    )
    parser.add_argument("--summary", action="store_true", help="Show counts only")
    parser.add_argument("--format", choices=["yaml", "json"], default="yaml")
    args = parser.parse_args(argv)
    try:
        nodes = []
        seen = set()
        for file in args.snapshot:
            row = json.loads(file.read_bytes())
            nodes.append(node_locality(row, summary=args.summary))
            if row["nodeUID"] in seen:
                parser.error("Duplicate Node UID; compare distinct nodes only")
            seen.add(row["nodeUID"])
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        parser.error("Cannot read a valid node-bound RHAII snapshot")
    result = {"nodes": nodes}
    if args.format == "json":
        print(json.dumps(result))
    else:
        print(yaml.safe_dump(result, sort_keys=False), end="")
    return 0
