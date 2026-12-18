"""Propose a review-only binding from a local Playbooks catalog and Kubernetes GETs."""

import argparse
import json
from pathlib import Path

from pydantic import PositiveInt
import yaml

from .core import digest
from .documents import VERSION, Label, Record, Slug, StaticBinding, load_yaml
from .inventory import (
    InventoryError,
    Kubernetes,
    list_objects,
    node_facts,
    pci_address,
    project_nads,
    shared_pools,
)
from .playbooks import _resolve
from .snapshots import enrich

PRODUCT = "nvidia.com/gpu.product"
INSTANCE = "node.kubernetes.io/instance-type"
GPU = "nvidia.com/gpu"


class Selection(Record):
    recipe: str
    project: Slug
    nodeType: Slug | None = None
    instanceType: Label | None = None
    domainSizes: list[PositiveInt] | None = None
    replayPorts: PositiveInt | None = None
    sharedResource: str | None = None
    sharedUnits: PositiveInt | None = None
    portSpeedMbps: PositiveInt | None = None
    advertisedMbps: PositiveInt | None = None
    allToAll: bool | None = None
    exclusivePorts: bool | None = None
    nads: list[Slug] | None = None


def source_layout(entry, body):
    manifest = load_yaml(body)
    spec = manifest["spec"]
    facts = entry["hardware"]["data"]
    gpu = facts["accelerators"]
    tp = spec["parallelism"]["tensor"]
    count = gpu["count_per_node"]
    if (
        manifest["kind"] != "LLMInferenceService"
        or manifest["apiVersion"] != "serving.kserve.io/v1alpha2"
        or gpu["vendor"] != "nvidia"
        or type(tp) is not int
        or tp <= 0
        or type(count) is not int
        or type(spec["replicas"]) is not int
        or entry["scope"] not in ("multi-node", "single-node")
        or "scaling" in spec
        or count != tp
        or spec["replicas"] != 1
    ):
        raise InventoryError("unsupported_layout")
    distributed = entry["scope"] == "multi-node"
    if (
        spec["parallelism"] != ({"pipeline": 2, "tensor": tp} if distributed else {"tensor": tp})
        or ("worker" in spec) != distributed
        or "prefill" in spec
    ):
        raise InventoryError("unsupported_layout")
    keys = set()
    for role in ("template", "worker") if distributed else ("template",):
        containers = spec[role]["containers"]
        if len(containers) != 1 or containers[0]["name"] != "main":
            raise InventoryError("unsupported_layout")
        for side in ("requests", "limits"):
            resources = containers[0]["resources"][side]
            devices = set(resources) - {"cpu", "memory"}
            if len(devices) != 1 or str(resources[next(iter(devices))]) != str(tp):
                raise InventoryError("unsupported_source_allocation")
            keys.update(devices)
    if len(keys) != 1 or not keys <= {GPU, "composite.dra.io/gpu-nic-pair"}:
        raise InventoryError("unsupported_source_allocation")
    return manifest, keys.pop()


def _source(catalog, selection):
    entries = [
        e for e in catalog["entries"] if e["identity"][1:] == [selection.recipe, "rhoai", "3.6"]
    ]
    if len(entries) != 1 or entries[0]["blocked"] or len(entries[0]["artifacts"]) != 1:
        raise InventoryError("expected_one_unblocked_rhoai_3.6_artifact")
    entry = entries[0]
    body = entry["artifacts"][0]["body"].encode()
    _, resource = source_layout(entry, body)
    facts = entry["hardware"]["data"]
    gpu = facts["accelerators"]
    distributed = entry["scope"] == "multi-node"
    req = {"transport": "none"}
    if distributed:
        network = facts.get("network", {})
        if network.get("inter_node_transport") != "roce" or network.get("rdma") is not True:
            raise InventoryError("unsupported_reference_network")
        count_ref = network.get("ports_per_node")
        speed = network.get("link_speed_gbps")
        if selection.replayPorts and count_ref is not None and count_ref != selection.replayPorts:
            raise InventoryError("reference_port_count_conflict")
        if (not count_ref or not speed) and not selection.replayPorts:
            raise InventoryError(
                "missing_reference_network: use --replay-ports only for a reviewed legacy layout"
            )
        req = {"transport": "roce", "portsPerNode": count_ref or selection.replayPorts}
        if "gpudirect" in network:
            req["gpudirect"] = network["gpudirect"]
        if speed is not None:
            if type(speed) not in (int, float) or speed <= 0 or int(speed * 1000) != speed * 1000:
                raise InventoryError("invalid_reference_speed")
            req["referenceMbps"] = int(speed * 1000)
        if selection.replayPorts:
            req["manualReplay"] = True
    elif any(
        (
            selection.replayPorts,
            selection.sharedResource,
            selection.sharedUnits,
            selection.portSpeedMbps,
            selection.advertisedMbps,
            selection.allToAll,
            selection.exclusivePorts,
            selection.nads,
        )
    ):
        raise InventoryError("unexpected_network_options")

    return entry, {
        "recipe": selection.recipe,
        "commit": catalog["build"]["source_sha"],
        "artifactDigest": digest(body),
        "hardwareDigest": "sha256:" + entry["compatibility_signature"]["hardware_sha256"],
        "accelerator": dict(
            vendor=gpu["vendor"],
            model=gpu["model"],
            variant=gpu["form_factor"],
            interconnect=gpu["intra_node_interconnect"],
        ),
        "gpuResource": resource,
        "network": req,
    }


def _network(reader, selection, nodes, count):
    pools = shared_pools(reader)
    candidates = {
        key: min(int(n["status"]["allocatable"].get(key, "0")) for n in nodes)
        for key in pools
        if not selection.sharedResource or key == selection.sharedResource
    }
    matches = [(key, units) for key, units in candidates.items() if units > 0]
    if len(matches) != 1:
        raise InventoryError(
            "expected_one_shared_rdma_pool: check NICClusterPolicy or select --shared-resource"
        )
    resource, units = matches[0]
    if selection.sharedUnits and selection.sharedUnits > units:
        raise InventoryError("insufficient_network_units")
    devices = {}
    for obj in project_nads(reader, selection.project):
        meta = obj["metadata"]
        name = meta["name"]
        if selection.nads and name not in selection.nads:
            continue
        if meta.get("deletionTimestamp") or meta["namespace"] != selection.project:
            continue
        config = json.loads(obj["spec"]["config"])
        chain = config.get("plugins", [config])
        if not chain or chain[0].get("type") != "host-device":
            continue
        addr = pci_address(chain[0].get("pciBusID"))
        if not addr:
            continue
        if meta.get("annotations", {}).get("k8s.v1.cni.cncf.io/resourceName") is not None:
            raise InventoryError("duplicate_writer")
        if addr in devices:
            raise InventoryError("duplicate_port: select one --nad per PCI address")
        devices[addr] = name
    if len(devices) != count or (
        selection.nads and sorted(selection.nads) != sorted(devices.values())
    ):
        raise InventoryError(
            "port_layout: select exactly the participating host-device NADs with repeated --nad"
        )
    names = selection.nads or [devices[key] for key in sorted(devices)]
    network = dict(
        mode="shared",
        transport="roce",
        resource=resource,
        allocatableUnits=units,
        unitsPerPod=selection.sharedUnits,
        allToAll=selection.allToAll,
        exclusivePorts=selection.exclusivePorts,
        rdma=True,
        ports=[
            dict(
                slot=f"p{i}",
                nad=name,
                interface=f"rail{i}",
                observedMbps=selection.portSpeedMbps,
                advertisedMbps=selection.advertisedMbps,
            )
            for i, name in enumerate(names)
        ],
    )
    return network, devices


def discover(
    catalog,
    reader,
    selection: Selection,
    *,
    snapshots=None,
    measurements=None,
    gpudirect=None,
    gpu_validation=None,
    collection=None,
):
    """Return a candidate, never an approval. Generic GFD labels cannot prove the variant."""
    entry, source = _source(catalog, selection)
    gpu = source["accelerator"]
    count = entry["hardware"]["data"]["accelerators"]["count_per_node"]
    product = f"NVIDIA-{gpu['model']}"
    nodes = list_objects(reader, "/api/v1/nodes", labelSelector=PRODUCT)
    groups = set()
    for n in nodes:
        labels = n["metadata"]["labels"]
        instance = labels.get(INSTANCE)
        if selection.instanceType and instance != selection.instanceType:
            continue
        if labels.get(PRODUCT) in (product, product + "-" + gpu["variant"]) and labels.get(
            "nvidia.com/gpu.count"
        ) == str(count):
            groups.add((labels[PRODUCT], instance))
    if len(groups) != 1:
        raise InventoryError(
            "expected_one_matching_gpu_pool: check GPU shape or select --instance-type"
        )
    observed, instance = next(iter(groups))
    selector = {PRODUCT: observed, "nvidia.com/gpu.count": str(count)}
    if instance:
        selector[INSTANCE] = instance
    selected = [
        n for n in nodes if all(n["metadata"]["labels"].get(k) == v for k, v in selector.items())
    ]
    facts = [node_facts(n, selector, GPU) for n in selected]
    if len({x["uid"] for x in facts}) != len(facts) or len({x["arch"] for x in facts}) != 1:
        raise InventoryError("ambiguous_pool")
    if not all(x["ready"] and x["dedicated"] is True and x["gpuUnits"] == count for x in facts):
        raise InventoryError("pool_not_ready_or_not_dedicated")
    req = source["network"]
    network = None
    devices = {}
    if req["transport"] != "none":
        if len(facts) < 2:
            raise InventoryError("insufficient_nodes")
        network, devices = _network(reader, selection, selected, req["portsPerNode"])
    site = dict(
        project=selection.project,
        nodeType=selection.nodeType or f"{gpu['model'].lower()}-{count}-{req['transport']}",
        nodeSelector=selector,
        nodes=len(facts),
        accelerator=gpu,
        dedicated=True,
        gpusPerNode=count,
        domainSizes=selection.domainSizes,
        allocatableMilliCPU=min(x["allocatableMilliCPU"] for x in facts),
        allocatableBytes=min(x["allocatableBytes"] for x in facts),
        gpuResource=GPU,
        network=network,
    )
    candidate = dict(apiVersion=VERSION, kind="DiscoveredBinding", source=source, site=site)
    if gpu_validation is not None and (gpudirect is None or not snapshots or not network):
        raise InventoryError("gpu_validation_requires_review_and_pretest_snapshots")
    if collection is not None:
        from .collector import collect

        if snapshots is not None:
            raise InventoryError("choose_collection_or_snapshots")
        snapshots = collect(reader, collection, selected)
    if gpudirect is not None and (not snapshots or not network):
        raise InventoryError("gpudirect_requires_network_snapshots")
    if snapshots is not None:
        candidate["snapshot"] = enrich(site, facts, snapshots, devices, gpudirect)
    if gpu_validation is not None:
        from .gpudirect import bind_transfers

        network["gpudirect"]["transfers"] = bind_transfers(
            gpu_validation, candidate["snapshot"], snapshots, devices
        )
    if measurements is not None:
        if not snapshots or not network:
            raise InventoryError("measurements_require_network_snapshots")
        from .snapshots import bind_measurements

        network["measurements"] = bind_measurements(
            measurements, candidate["snapshot"], facts, devices
        )
    binding = StaticBinding.model_validate(candidate)
    _resolve(entry, binding)
    return binding.model_dump(exclude_none=True, exclude_unset=True)


def discover_cli(argv):
    parser = argparse.ArgumentParser(prog="adapter discover", description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument("--client", choices=["oc", "kubectl"], default="oc")
    parser.add_argument("--recipe", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument(
        "--collect-image",
        help="Opt in to temporary collector pods; use 'fork' for the pinned RHAII build or a trusted image@sha256:digest",
    )
    parser.add_argument("--collect-namespace")
    parser.add_argument("--collect-scope", choices=["guest", "physical-host"])
    parser.add_argument(
        "--collect-output", type=Path, help="New private directory for raw snapshots"
    )
    parser.add_argument("--collect-runtime")
    parser.add_argument("--collect-account")
    parser.add_argument(
        "--gpu-validation",
        type=Path,
        help="Trusted GPU-buffer test YAML; requires --snapshot and --gpudirect-review",
    )
    parser.add_argument(
        "--collect-gpu-taint",
        help="Exact nvidia.com/gpu NoSchedule value to tolerate on collector pods",
    )
    parser.add_argument(
        "--gpudirect-review", type=Path, help="Private, snapshot-pinned stack review YAML"
    )
    parser.add_argument(
        "--advertised-speed-mbps",
        dest="advertisedMbps",
        type=int,
        help="Provider-advertised per-port line rate, separate from device observations",
    )
    parser.add_argument(
        "--measurements",
        type=Path,
        help="Private YAML with scoped, one-way benchmark results; requires snapshots",
    )
    parser.add_argument(
        "--snapshot",
        action="append",
        type=Path,
        help="Private RHAII JSON; supply one per selected node",
    )
    parser.add_argument("--node-type", dest="nodeType")
    parser.add_argument("--instance-type", dest="instanceType")
    parser.add_argument(
        "--nad",
        action="append",
        dest="nads",
        help="Participating host-device NAD in rail order; repeat for each port",
    )
    parser.add_argument("--shared-resource", dest="sharedResource")
    parser.add_argument(
        "--shared-units", dest="sharedUnits", type=int, help="Site-declared RDMA units per pod"
    )
    parser.add_argument(
        "--port-speed-mbps",
        dest="portSpeedMbps",
        type=int,
        help="Uniform observed target port speed; must agree with snapshots",
    )
    parser.add_argument(
        "--replay-ports",
        dest="replayPorts",
        type=int,
        help="Explicit port count for a reviewed legacy recipe lacking network fields",
    )
    parser.add_argument(
        "--domain-sizes",
        dest="domainSizes",
        type=int,
        nargs="+",
        help="Verified NVLink domain widths on each node",
    )
    parser.add_argument(
        "--all-to-all",
        dest="allToAll",
        action="store_true",
        default=None,
        help="Attest full reachability between participating ports",
    )
    parser.add_argument(
        "--exclusive-ports",
        dest="exclusivePorts",
        action="store_true",
        default=None,
        help="Optionally attest separate control of other NIC users; not required for whole-node GPU placement",
    )
    args = vars(parser.parse_args(argv))
    reader = Kubernetes(args.pop("kubeconfig"), args.pop("client"))
    path = args.pop("catalog")
    options = {
        k.removeprefix("collect_"): args.pop(k)
        for k in list(args)
        if k.startswith("collect_") and args[k] is not None
    }
    args = {k: v for k, v in args.items() if not k.startswith("collect_")}
    if options and (
        args["snapshot"] or not {"image", "namespace", "scope", "output"} <= options.keys()
    ):
        parser.error(
            "Use --collect-image, --collect-namespace, --collect-scope and --collect-output together instead of --snapshot"
        )
    try:
        from .collector import Collection

        files = args.pop("snapshot")
        evidence = args.pop("measurements")
        review = args.pop("gpudirect_review")
        transfers = args.pop("gpu_validation")
        snapshots = [json.loads(f.read_bytes()) for f in files] if files else None
        binding = discover(
            json.loads(path.read_bytes()),
            reader,
            Selection.model_validate(args),
            collection=Collection.model_validate(options) if options else None,
            snapshots=snapshots,
            measurements=load_yaml(evidence.read_bytes()) if evidence else None,
            gpudirect=load_yaml(review.read_bytes()) if review else None,
            gpu_validation=load_yaml(transfers.read_bytes()) if transfers else None,
        )
    except InventoryError as exc:
        parser.error(str(exc))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError):
        parser.error("Invalid catalog, discovery option or inventory response")
    print(yaml.safe_dump(binding, sort_keys=False), end="")
    return 0
