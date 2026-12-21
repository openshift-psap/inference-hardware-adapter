import json
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from inference_hardware_adapter import (
    ApprovalStore,
    SharedInventory,
    adapt,
    approve_class,
    discover_classes,
    inventory_document,
    load_yaml,
    match_catalog,
    match_snapshot,
    review_classes,
    revoke_class,
)
from inference_hardware_adapter.core import digest
import yaml
from inference_hardware_adapter.offers import PAIR, SLICES, STATES
from inference_hardware_adapter.platforms import DSC_GROUP
from inference_hardware_adapter.infrastructure import CLUSTER_INFRA
from inference_hardware_adapter.discovery import Selection, discover
from inference_hardware_adapter.inventory import InventoryError, Kubernetes, report_summary

ROOT = Path(__file__).resolve().parents[1] / "fixtures/kimi-k3/rhoai-3.6"
SOURCE = (ROOT / "reference.yaml").read_bytes()


class Reader:
    def __init__(self, profile):
        self.calls = []
        self.nodes = [
            {
                "metadata": {
                    "uid": f"private-node-{i}",
                    "labels": {
                        **profile["site"]["nodeSelector"],
                        "nvidia.com/gpu.product": "NVIDIA-H200",
                        "nvidia.com/gpu.count": "8",
                        "nvidia.com/gpu.sharing-strategy": "none",
                        "nvidia.com/gpu.replicas": "1",
                        "nvidia.com/mig.config": "all-disabled",
                        "nvidia.com/mig.config.state": "success",
                    },
                },
                "status": {
                    "allocatable": {
                        "cpu": "32500m",
                        "memory": "512Gi",
                        "nvidia.com/gpu": "8",
                        "nvidia.com/roce": "1",
                    },
                    "conditions": [{"type": "Ready", "status": "True"}],
                    "nodeInfo": {"architecture": "amd64"},
                },
            }
            for i in range(2)
        ]
        self.nads = [
            {
                "metadata": {"namespace": "kimi-k3", "name": p["nad"], "uid": f"private-nad-{i}"},
                "spec": {
                    "config": json.dumps(
                        {"plugins": [{"type": "host-device", "pciBusID": f"0000:0{i}:00.0"}]}
                    )
                },
            }
            for i, p in enumerate(profile["site"]["network"]["ports"])
        ]
        self.version = "41"
        self.platform = None
        self.release = "3.6.0"
        self.pools = [{"resourcePrefix": "nvidia.com", "resourceName": "roce", "rdmaHcaMax": 8}]

    def get(self, path):
        self.calls.append(path)
        url = urlsplit(path)
        if url.path == CLUSTER_INFRA:
            if self.platform is None:
                raise InventoryError("forbidden")
            return {"status": {"platformStatus": {"type": self.platform}}}
        if url.path == DSC_GROUP:
            if self.release == "forbidden":
                raise InventoryError("forbidden")
            return {"preferredVersion": {"version": "v3"}}
        if url.path == DSC_GROUP + "/v3/datascienceclusters":
            return {
                "metadata": {"resourceVersion": "91"},
                "items": [
                    {
                        "metadata": {},
                        "status": {
                            "phase": "Ready",
                            "release": {
                                "name": "OpenShift AI Self-Managed",
                                "version": self.release,
                            },
                        },
                    }
                ]
                if self.release
                else [],
            }
        if url.path == "/apis/mellanox.com/v1alpha1/nicclusterpolicies":
            plugin = {"config": json.dumps({"configList": self.pools})}
            policy = {
                "metadata": {"uid": "private-policy"},
                "status": {"state": "ready"},
                "spec": {"rdmaSharedDevicePlugin": plugin},
            }
            return {"metadata": {"resourceVersion": "70"}, "items": [policy]}
        if url.path == "/api/v1/nodes":
            query = parse_qs(url.query)
            if "labelSelector" not in query:
                if getattr(self, "deny_labels", False):
                    raise InventoryError("forbidden")
                return {
                    "metadata": {"resourceVersion": self.version},
                    "items": self.nodes + getattr(self, "outside", []),
                }
            if len(self.nodes) > 1 and "continue" not in query:
                return {
                    "metadata": {"resourceVersion": "41", "continue": "page+2"},
                    "items": self.nodes[:1],
                }
            if "continue" in query:
                assert query["continue"] == ["page+2"]
                return {"metadata": {"resourceVersion": self.version}, "items": self.nodes[1:]}
            return {"metadata": {"resourceVersion": "41"}, "items": self.nodes}
        assert (
            url.path == "/apis/k8s.cni.cncf.io/v1/namespaces/kimi-k3/network-attachment-definitions"
        )
        return {"metadata": {"resourceVersion": "62"}, "items": self.nads}


@pytest.fixture
def pool():
    profile = load_yaml((ROOT / "site.yaml").read_bytes())
    return Reader(profile), profile


def inspect(reader, profile):
    return inventory_document(reader, [profile])["pools"][0]


def catalog(profile, network):
    facts = {
        "accelerators": {
            "vendor": "nvidia",
            "model": "H200",
            "form_factor": "SXM",
            "count_per_node": 8,
            "intra_node_interconnect": "nvlink",
        },
        "network": network,
    }
    entry = {
        "identity": ["kimi-k3", profile["source"]["recipe"], "rhoai", "3.6"],
        "scope": "multi-node",
        "blocked": False,
        "hardware": {"data": facts},
        "artifacts": [{"body": SOURCE.decode(), "sha256": digest(SOURCE)[7:]}],
        "compatibility_signature": {"hardware_sha256": digest(facts)[7:]},
    }
    return {"build": {"source_sha": profile["source"]["commit"]}, "entries": [entry]}


def test_discover_legacy_requires_explicit_port_count_and_site_facts(pool):
    reader, p = pool
    data = catalog(p, {"inter_node_transport": "roce", "rdma": True})
    args = dict(recipe=p["source"]["recipe"], project="kimi-k3")
    with pytest.raises(InventoryError, match="missing_reference_network"):
        discover(data, reader, Selection(**args))
    assert not reader.calls
    candidate = discover(data, reader, Selection(**args, replayPorts=8))
    assert candidate["kind"] == "DiscoveredBinding"
    assert "domainSizes" not in candidate["site"]
    network = candidate["site"]["network"]
    assert network["resource"] == "nvidia.com/roce"
    assert not {"unitsPerPod", "allToAll", "exclusivePorts"} & network.keys()
    assert "private-" not in json.dumps(candidate)
    assert "manifest" not in adapt(SOURCE, candidate)
    assert {"missing_binding", "missing_evidence"} <= {
        r["code"] for r in inspect(reader, candidate)["issues"]
    }


def snapshot(uid, width=8):
    return {
        "apiVersion": "inventory.rhaii.io/v1alpha1",
        "kind": "NodeHardwareSnapshot",
        "observedAt": "2026-12-17T18:00:00Z",
        "scope": "guest",
        "nodeUID": uid,
        "collectorVersion": "test",
        "gpus": [
            dict(
                uuid=f"GPU-{uid}-{i}",
                model="NVIDIA H200",
                bdf=f"0000:1{i}:00.0",
                peers={
                    f"GPU-{uid}-{j}": "NV18" if i // width == j // width else "SYS"
                    for j in range(8)
                    if i != j
                },
            )
            for i in range(8)
        ],
        "ports": [
            dict(
                bdf=f"0000:0{i}:00.0",
                hca=f"mlx5_{7 - i}",
                number=1,
                state="ACTIVE",
                layer="Ethernet",
                rateMbps=200000,
            )
            for i in range(8)
        ],
    }


def discover_with_snapshots(reader, p, snapshots):
    data = catalog(p, {"inter_node_transport": "roce", "rdma": True})
    opts = Selection(
        recipe=p["source"]["recipe"],
        project="kimi-k3",
        replayPorts=8,
        sharedUnits=1,
        allToAll=True,
        exclusivePorts=True,
    )
    return discover(data, reader, opts, snapshots=snapshots)


@pytest.fixture
def registration_pool(pool):
    reader, p = pool
    rows = [snapshot(n["metadata"]["uid"]) for n in reader.nodes]
    for row in rows:
        row["stack"] = dict(
            kernel="5.14.0",
            nvidiaFlavor="open",
            modules={
                name: dict(
                    state="live",
                    version="580" if name.startswith("nvidia") else "2610",
                    srcversion=name,
                )
                for name in (
                    "nvidia",
                    "nvidia_peermem",
                    "ib_core",
                    "ib_uverbs",
                    "mlx5_core",
                    "mlx5_ib",
                )
            },
        )
        for dev in row["ports"] + row["gpus"]:
            dev.update(
                driver="nvidia" if "uuid" in dev else "mlx5_core",
                verbsVisible=True,
                ancestry=["pci0000:00", dev["bdf"]],
            )
    data = catalog(
        p,
        dict(
            inter_node_transport="roce",
            rdma=True,
            ports_per_node=8,
            link_speed_gbps=200,
            gpudirect="required",
        ),
    )
    args = Selection(
        recipe=p["source"]["recipe"],
        project="kimi-k3",
        sharedUnits=1,
        exclusivePorts=True,
        allToAll=True,
    )

    def candidate(review=None, validation=None):
        return discover(
            data, reader, args, snapshots=rows, gpudirect=review, gpu_validation=validation
        )

    def result(c):
        return adapt(SOURCE, c, reader=reader, approved=[inspect(reader, c)["revision"]])

    initial = candidate()
    review = dict(
        snapshot=initial["snapshot"],
        registration="peermem",
        reviewedAt="2026-12-17T20:56:00Z",
        build=dict(
            distribution="doca-ofed",
            kernel="5.14.0",
            nvidiaVersion="580",
            mlx5Version="2610",
            mlx5CoreSource="mlx5_core",
            mlx5IbSource="mlx5_ib",
            ibCoreSource="ib_core",
            uverbsSource="ib_uverbs",
        ),
    )
    return reader, rows, candidate, result, review


def test_registration_review_and_conflicts(registration_pool):
    reader, rows, candidate, result, review = registration_pool
    assert result(candidate())["compatibility"]["decision"] == "indeterminate"
    assert inspect(reader, candidate(review))["gpudirect"]["peermem"]["status"] == "unknown"
    review["declared"] = True
    valid = candidate(review)
    assert inspect(reader, valid)["gpudirect"]["peermem"]["status"] == "declared"
    assert "manifest" in result(valid)
    for change, decision in [
        ({"declared": False}, "incompatible"),
        ({"knownFailure": True}, "unsupported"),
        ({"registration": "dma-buf"}, "incompatible"),
        ({"build": dict(review["build"], distribution="inbox")}, "unsupported"),
        ({"build": dict(review["build"], mlx5IbSource="other")}, "indeterminate"),
    ]:
        r = result(candidate({**review, **change}))
        assert "manifest" not in r and r["compatibility"]["decision"] == decision
        if decision == "unsupported":
            assert r["compatibility"]["conflicts"][0]["blocking"]
    rows[0]["stack"]["modules"]["nvidia_peermem"]["version"] = "570"
    with pytest.raises(InventoryError, match="gpudirect_snapshot_mismatch"):
        candidate(review)
    review["snapshot"] = candidate()["snapshot"]
    check = inspect(reader, candidate(review))["gpudirect"]
    assert check["peermem"]["status"] == "unsupported" and not check["dma-buf"]["blockers"]
    rows[0]["stack"]["modules"]["nvidia_peermem"]["version"] = "580"
    for row in rows:
        row["scope"] = "physical-host"
        row["stack"]["nvidiaFlavor"] = "proprietary"
    review.pop("declared")
    review["snapshot"] = candidate()["snapshot"]
    check = inspect(reader, candidate(review))["gpudirect"]
    assert check["peermem"]["status"] == "expected" and check["dma-buf"]["status"] == "unsupported"
    rows[1]["ports"][7]["verbsVisible"] = False
    review["snapshot"] = candidate()["snapshot"]
    assert (
        inspect(reader, candidate(dict(review, declared=True)))["gpudirect"]["peermem"]["status"]
        == "unknown"
    )


def test_directional_gpu_validation(registration_pool):
    reader, rows, candidate, result, review = registration_pool
    endpoints = [
        dict(nodeUID=r["nodeUID"], gpuUUID=r["gpus"][0]["uuid"], bdf=r["ports"][0]["bdf"], port=1)
        for r in rows
    ]
    sample = dict(
        source=endpoints[0],
        destination=endpoints[1],
        registration="peermem",
        outcome="passed",
        measuredMbps=386180,
        buffer="gpu",
        benchmark="ib-write-bw",
        observedAt="2026-12-17T19:00:00Z",
    )
    reverse = dict(sample, source=endpoints[1], destination=endpoints[0])
    doc = dict(
        snapshot=review["snapshot"],
        samples=[sample, reverse, sample, dict(sample, registration="dma-buf")],
    )
    c = candidate(review, doc)
    assert "private-node" not in json.dumps(c) and "0000:00:00.0" not in json.dumps(c)
    summary = inspect(reader, c)
    assert summary["revision"] != inspect(reader, candidate(review))["revision"]
    checks = summary["gpudirect"]
    assert checks["peermem"]["passedPaths"] == 2 and checks["dma-buf"]["passedPaths"] == 1
    assert checks["peermem"]["fullMeshPaths"] == 8192 and checks["peermem"]["status"] == "unknown"
    assert "manifest" not in result(c)
    failure = dict(sample, outcome="failed")
    del failure["measuredMbps"]
    doc["samples"].append(failure)
    blocked = candidate(dict(review, declared=True), doc)
    report = inspect(reader, blocked)["gpudirect"]
    assert report["peermem"]["status"] == "failed" and report["peermem"]["passedPaths"] == 1
    assert report["dma-buf"]["failedPaths"] == 0
    assert result(blocked)["compatibility"]["decision"] == "incompatible"
    assert result(blocked)["compatibility"]["conflicts"][0]["blocking"]
    for key, value in [
        ("gpuUUID", endpoints[1]["gpuUUID"]),
        ("port", 2),
        ("nodeUID", "other"),
        ("bdf", "0000:ff:00.0"),
    ]:
        with pytest.raises(InventoryError, match="gpu_validation"):
            candidate(
                review, dict(doc, samples=[dict(sample, source={**sample["source"], key: value})])
            )
    with pytest.raises(InventoryError, match="time_mismatch"):
        candidate(review, dict(doc, samples=[dict(sample, observedAt="2025-01-01T00:00:00Z")]))
    with pytest.raises(InventoryError, match="snapshot_mismatch"):
        candidate(review, dict(doc, snapshot={**doc["snapshot"], "evidence": "sha256:" + "0" * 64}))
    with pytest.raises(ValueError):
        candidate(review, dict(doc, samples=[dict(sample, buffer="host")]))


def test_complete_gpu_path_coverage_requires_supported_stack():
    from inference_hardware_adapter.documents import DirectEvidence

    check = dict(blockers=[], missing=[], diagnostics=["physical-acs-hidden"])
    sample = dict(
        sourceNode="node-0",
        destinationNode="node-1",
        sourceGpu="gpu-0",
        destinationGpu="gpu-0",
        sourceNad="rail",
        destinationNad="rail",
        registration="dma-buf",
        observedAt="2026-12-17T20:00:00Z",
        buffer="gpu",
        benchmark="ib-write-bw",
        outcome="passed",
        measuredMbps=123,
    )
    ev = DirectEvidence(
        checks={"dma-buf": check, "peermem": check},
        registration="dma-buf",
        reviewedAt="2026-12-17T20:05:00Z",
        reviewDigest="sha256:" + "1" * 64,
        transfers=[sample, dict(sample, sourceNode="node-1", destinationNode="node-0")],
    )
    assert ev.status("dma-buf", 2) == "validated"
    assert ev.status("peermem", 2) == "unknown"
    ev.checks["dma-buf"].missing.append("unmatched-build")
    assert ev.status("dma-buf", 2) == "unknown"
    ev.checks["dma-buf"].blockers.append("inbox-only")
    assert ev.status("dma-buf", 2) == "unsupported"


@pytest.fixture
def class_inputs(pool):
    reader, _ = pool
    slices = []
    states = []
    snapshots = []
    for i, node in enumerate(reader.nodes):
        name = f"private-worker-{i}"
        node["metadata"]["name"] = name
        row = snapshot(node["metadata"]["uid"])
        snapshots.append(row)
        devices = []
        for j, (gpu, nic) in enumerate(zip(row["gpus"], row["ports"])):
            for dev in (gpu, nic):
                dev["ancestry"] = ["pci0000:80", f"0000:80:0{j}.0", dev["bdf"]]
            devices.append(
                dict(
                    name=f"pair-{j}",
                    attributes={
                        "composite/compositionName": {"string": "gpu-nic-pair"},
                        "gpu/pciBusID": {"string": gpu["bdf"]},
                        "nic/pciAddress": {"string": nic["bdf"]},
                        "nic/rdma": {"bool": True},
                    },
                )
            )
        slices.append(
            dict(
                metadata=dict(name=name),
                spec=dict(
                    nodeName=name,
                    driver="composite.dra.io",
                    pool=dict(name=name, generation=1, resourceSliceCount=1),
                    devices=devices,
                ),
            )
        )
        interfaces = []
        observed = []
        for j, nic in enumerate(row["ports"]):
            key = f"vf{j}"
            node["status"]["allocatable"]["openshift.io/" + key] = "8"
            interfaces.append(
                dict(
                    pciAddress=nic["bdf"],
                    vfGroups=[
                        dict(resourceName=key, vfRange="0-7", isRdma=True, deviceType="netdevice")
                    ],
                )
            )
            observed.append(dict(pciAddress=nic["bdf"], numVfs=8))
        states.append(
            dict(
                metadata=dict(name=name),
                spec=dict(interfaces=interfaces),
                status=dict(syncStatus="Succeeded", interfaces=observed),
            )
        )
    read = reader.get

    def get(path):
        key = urlsplit(path).path
        if key in (SLICES, STATES):
            return {
                "metadata": {"resourceVersion": "90"},
                "items": slices if key == SLICES else states,
            }
        return read(path)

    reader.get = get
    return reader, snapshots, slices, states


def test_recipe_independent_alternatives_and_stable_revision(class_inputs):
    reader, rows, slices, states = class_inputs
    report = discover_classes(reader, rows)
    assert report["reviewOnly"] and not report["providerErrors"]
    (c,) = report["classes"]
    assert c["nodes"] == 2 and c["selector"]
    assert c["hardware"]["gpusPerNode"] == 8 and c["hardware"]["nvlinkPeers"] == {"NV18": 56}
    assert c["hardware"]["formFactor"] is None and "confirm_form_factor" in c["review"]
    a = c["allocations"]
    assert a["devicePlugin"]["units"] == 8 and a["shared"]["unitsByResource"] == {
        "nvidia.com/roce": 1
    }
    assert a["composite"] == dict(
        resource=PAIR, pairs=8, endpointMatch=True, visibleRoots={"shared": 8}
    )
    assert a["sriov"]["distinctPFs"] == 8 and a["sriov"]["allPfPodCapacity"] == 8
    assert sum(a["sriov"]["vfUnitsByResource"].values()) == 64
    assert "private-" not in json.dumps(report) and "0000:" not in json.dumps(report)
    rows[0]["ports"].reverse()
    rows[0]["observedAt"] = "2026-12-18T20:00:00Z"
    states[0]["spec"]["interfaces"].reverse()
    slices.reverse()
    reader.nodes.reverse()
    assert discover_classes(reader, rows) == report
    rows[1]["stack"] = {"kernel": "changed"}
    (changed,) = discover_classes(reader, rows)["classes"]
    assert changed["classId"] == c["classId"] and changed["revision"] != c["revision"]
    rows[1]["nodeUID"] = "replaced"
    with pytest.raises(InventoryError, match="membership_changed"):
        discover_classes(reader, rows)


def test_network_variation_does_not_split_gpu_pool_or_relax_selector_closure(class_inputs):
    reader, rows, slices, states = class_inputs
    (original,) = discover_classes(reader, rows)["classes"]
    rows[0]["ports"][0]["rateMbps"] = 100000
    (current,) = discover_classes(reader, rows)["classes"]
    assert current["selector"] == original["selector"]
    assert current["revision"] == original["revision"]
    assert current["hardware"]["rdmaPorts"] is None
    assert "mixed_rdma_ports" in current["review"]
    reader.nodes[0]["metadata"]["labels"]["nvidia.com/gpu.sharing-strategy"] = "time-slicing"
    report = discover_classes(reader, rows)
    assert report["skipped"] == {"unconfirmed_or_shared_gpu": 1}
    assert report["classes"][0]["selector"] is None


def test_local_gpu_consent_survives_partial_network_and_dra_discovery(
    class_inputs, tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    reader, rows, slices, states = class_inputs
    (c,) = discover_classes(reader, rows)["classes"]
    store = ApprovalStore(tmp_path / "cluster")
    approved = approve_class(
        reader, store, rows, class_id=c["classId"], revision=c["revision"], form_factor="SXM"
    )
    slices.pop()
    states.clear()
    reader.nodes[0]["status"]["allocatable"].pop("nvidia.com/roce")
    rows[0]["ports"].clear()
    rows[0]["stack"] = {"modules": {"mlx5_ib": {"version": "new"}}}
    (current,) = review_classes(reader, store, rows)["classes"]
    assert current["localApproval"] == approved
    assert set(current["allocations"]) == {"devicePlugin"}
    reader.nodes[0]["status"]["allocatable"].pop("nvidia.com/gpu")
    assert review_classes(reader, store, rows)["classes"][0]["localApproval"]["state"] == "stale"


@pytest.mark.parametrize("case", ["partial", "duplicate", "mismatch", "aggregate", "range"])
def test_ambiguous_provider_does_not_inflate_capacity(class_inputs, case):
    reader, rows, slices, states = class_inputs
    for item in list(slices):
        spec = item["spec"]
        if case == "partial":
            newer = deepcopy(item)
            newer["spec"]["pool"].update(generation=2, resourceSliceCount=2)
            slices.append(newer)
        elif case == "duplicate":
            spec["devices"][1]["attributes"] = spec["devices"][0]["attributes"]
        elif case == "mismatch":
            spec["devices"][0]["attributes"]["nic/pciAddress"]["string"] = "0000:ff:00.0"
    for state in states:
        group = state["spec"]["interfaces"][1]["vfGroups"][0]
        if case == "aggregate":
            group["resourceName"] = "vf0"
        elif case == "range":
            group["vfRange"] = "0-3"
    (c,) = discover_classes(reader, rows)["classes"]
    assert c["hardware"]["gpusPerNode"] == 8 and c["allocations"]["devicePlugin"]["units"] == 8
    assert ("sriov" if case in ("aggregate", "range") else "composite") not in c["allocations"]


def test_class_discovery_optional_provider_failure_and_no_snapshots(class_inputs):
    reader, _, _, _ = class_inputs
    (c,) = discover_classes(reader)["classes"]
    assert c["hardware"]["rdmaPorts"] is None and c["hardware"]["domainSizes"] is None
    assert c["allocations"]["composite"]["endpointMatch"] is None
    read = reader.get

    def limited(path):
        if not path.startswith("/api/v1/nodes?"):
            raise InventoryError("forbidden")
        return read(path)

    reader.get = limited
    report = discover_classes(reader)
    assert report["providerErrors"] == dict(
        shared="forbidden", sriov="forbidden", composite="forbidden"
    )
    assert list(report["classes"][0]["allocations"]) == ["devicePlugin"]
    reader.version = "changed"
    with pytest.raises(InventoryError, match="incomplete_list"):
        discover_classes(reader)


def test_snapshot_replay_derives_topology_and_per_port_floor(pool):
    reader, p = pool
    snapshots = [snapshot(n["metadata"]["uid"]) for n in reader.nodes]
    snapshots[0]["ports"][3]["rateMbps"] = 100000
    candidate = discover_with_snapshots(reader, p, snapshots)
    assert "private-" not in json.dumps(candidate)
    assert candidate["site"]["domainSizes"] == [8]
    ports = candidate["site"]["network"]["ports"]
    assert [port["observedMbps"] for port in ports] == [200000] * 3 + [100000] + [200000] * 4
    snapshots.reverse()
    snapshots[0]["observedAt"] = "2026-12-18T00:00:00Z"
    snapshots[0]["ports"].reverse()
    assert candidate == discover_with_snapshots(reader, p, snapshots)
    rev = inspect(reader, candidate)["revision"]
    assert "manifest" in adapt(SOURCE, candidate, reader=reader, approved=[rev])
    reader.nodes[0]["metadata"]["uid"] = "new-node"
    review = inspect(reader, candidate)
    assert "stale_revision" in {issue["code"] for issue in review["issues"]}
    assert "manifest" not in adapt(SOURCE, candidate, reader=reader, approved=[review["revision"]])


def test_snapshot_replay_identifies_split_domains(pool):
    reader, p = pool
    candidate = discover_with_snapshots(
        reader, p, [snapshot(n["metadata"]["uid"], 4) for n in reader.nodes]
    )
    assert candidate["site"]["domainSizes"] == [4, 4]
    assert "untested_nvlink_domains" in {i["code"] for i in inspect(reader, candidate)["issues"]}


def test_measured_payload_is_scoped_and_does_not_replace_either_rate(pool):
    reader, p = pool
    snapshots = [snapshot(n["metadata"]["uid"]) for n in reader.nodes]
    data = catalog(
        p,
        {"inter_node_transport": "roce", "rdma": True, "ports_per_node": 8, "link_speed_gbps": 400},
    )
    args = Selection(
        recipe=p["source"]["recipe"],
        project="kimi-k3",
        sharedUnits=1,
        advertisedMbps=400000,
        allToAll=True,
        exclusivePorts=True,
    )
    initial = discover(data, reader, args, snapshots=snapshots)
    pins = initial["snapshot"]
    measured = {
        "snapshot": pins,
        "samples": [
            {
                "source": {"nodeUID": snapshots[0]["nodeUID"], "bdf": "0000:07:00.0"},
                "destination": {"nodeUID": snapshots[1]["nodeUID"], "bdf": "0000:07:00.0"},
                "observedAt": "2026-12-17T20:48:00Z",
                "measuredMbps": 386120,
                "buffer": "host",
                "benchmark": "ib-write-bw",
            }
        ],
    }
    candidate = discover(data, reader, args, snapshots=snapshots, measurements=measured)
    summary = inspect(reader, candidate)
    assert "private-" not in json.dumps(candidate)
    assert "0000:07:00.0" not in json.dumps(summary)
    assert len(summary["portRates"]) == 8
    assert all(
        r["advertisedMbps"] == 400000 and r["observedMbps"] == 200000 for r in summary["portRates"]
    )
    (sample,) = summary["measurements"]
    assert sample["sourceNad"] == sample["destinationNad"] == "dhcp-host-device-port-8"
    assert sample["measuredMbps"] == 386120 and sample["buffer"] == "host"
    previous = inspect(reader, initial)["revision"]
    assert previous != summary["revision"]
    assert "manifest" not in adapt(SOURCE, candidate, reader=reader, approved=[previous])
    result = adapt(SOURCE, candidate, reader=reader, approved=[summary["revision"]])
    assert result["compatibility"]["decision"] == "compatible_with_warnings"
    assert {r["code"] for r in result["compatibility"]["reasons"]} == {
        "network_speed_below_reference",
        "network_rate_discrepancy",
    }
    assert all(not conflict["blocking"] for conflict in result["compatibility"]["conflicts"])
    assert (
        result["manifest"] == adapt(SOURCE, initial, reader=reader, approved=[previous])["manifest"]
    )
    for key, value in (("nodeUID", "unrelated"), ("bdf", "0000:ff:00.0")):
        invalid = deepcopy(measured)
        invalid["samples"][0]["source"][key] = value
        with pytest.raises(InventoryError, match="measurement_"):
            discover(data, reader, args, snapshots=snapshots, measurements=invalid)
    measured["snapshot"] = {**pins, "membership": "old"}
    with pytest.raises(InventoryError, match="measurement_snapshot_mismatch"):
        discover(data, reader, args, snapshots=snapshots, measurements=measured)


@pytest.mark.parametrize(
    "case", ["missing", "duplicate", "peers", "asymmetric", "port", "down", "mixed", "scope"]
)
def test_incomplete_snapshot_never_supplies_defaults(pool, case):
    reader, p = pool
    rows = [snapshot(n["metadata"]["uid"]) for n in reader.nodes]
    if case == "missing":
        rows.pop()
    if case == "duplicate":
        rows[0] = rows[1]
    if case == "peers":
        rows[0]["gpus"][0]["peers"].popitem()
    if case == "asymmetric":
        rows[0]["gpus"][0]["peers"]["GPU-private-node-0-1"] = "SYS"
    if case == "port":
        rows[0]["ports"].append(dict(rows[0]["ports"][0], number=2))
    if case == "down":
        rows[1]["ports"][0]["state"] = "DOWN"
    if case == "mixed":
        rows[1] = snapshot(rows[1]["nodeUID"], 4)
    if case == "scope":
        rows[0]["scope"] = "unknown"
    with pytest.raises(InventoryError, match="snapshot"):
        discover_with_snapshots(reader, p, rows)


def test_discovery_joins_sources_and_invalidates_policy_drift(pool):
    reader, p = pool
    data = catalog(
        p,
        {"inter_node_transport": "roce", "rdma": True, "ports_per_node": 8, "link_speed_gbps": 400},
    )
    opts = Selection(
        recipe=p["source"]["recipe"],
        project="kimi-k3",
        domainSizes=[8],
        sharedUnits=1,
        portSpeedMbps=200000,
        allToAll=True,
        exclusivePorts=True,
    )
    candidate = discover(data, reader, opts)
    reader.nodes.reverse()
    reader.nads.reverse()
    assert discover(data, reader, opts) == candidate
    assert candidate["source"]["network"]["referenceMbps"] == 400000
    assert candidate["site"]["allocatableMilliCPU"] == 32500
    assert "manifest" not in adapt(SOURCE, candidate)
    pins = [inspect(reader, candidate)["revision"]]
    review = adapt(SOURCE, candidate, reader=reader, approved=pins)
    assert review["compatibility"]["reasons"][0]["code"] == "network_speed_below_reference"
    expected = load_yaml((ROOT / "janus-shared-rdma.yaml").read_bytes())
    for role in ("template", "worker"):
        expected["spec"][role]["nodeSelector"] = candidate["site"]["nodeSelector"]
    assert review["manifest"] == expected
    reader.pools[0]["selectors"] = {"drivers": ["mlx5_core"]}
    assert "manifest" not in adapt(SOURCE, candidate, reader=reader, approved=pins)


@pytest.mark.parametrize(
    "case,error",
    [
        ("mixed", "expected_one_matching_gpu_pool"),
        ("alias", "duplicate_port"),
        ("missing", "port_layout"),
        ("ambiguous", "expected_one_shared_rdma_pool"),
        ("shared", "pool_not_ready_or_not_dedicated"),
        ("injection", "duplicate_writer"),
    ],
)
def test_discovery_refuses_to_guess(pool, case, error):
    reader, p = pool
    data = catalog(p, {"inter_node_transport": "roce", "rdma": True})
    if case == "mixed":
        reader.nodes[1]["metadata"]["labels"]["node.kubernetes.io/instance-type"] = "other"
    if case == "alias":
        reader.nads[0]["spec"] = reader.nads[1]["spec"]
    if case == "missing":
        reader.nads.pop()
    if case == "ambiguous":
        reader.pools.append({"resourceName": "other", "resourcePrefix": "example.com"})
        for node in reader.nodes:
            node["status"]["allocatable"]["example.com/other"] = "1"
    if case == "shared":
        reader.nodes[0]["metadata"]["labels"]["nvidia.com/gpu.sharing-strategy"] = "mps"
    if case == "injection":
        reader.nads[0]["metadata"]["annotations"] = {
            "k8s.v1.cni.cncf.io/resourceName": "example.com/roce"
        }
    with pytest.raises(InventoryError, match=error):
        discover(
            data, reader, Selection(recipe=p["source"]["recipe"], project="kimi-k3", replayPorts=8)
        )


def test_single_node_discovery_does_not_read_network_resources(pool):
    reader, p = pool
    data = catalog(p, {"required": False})
    glm = next((ROOT.parents[1] / "glm-5.3-flash").rglob("llminferenceservice.yaml")).read_bytes()
    entry = data["entries"][0]
    entry["scope"] = "single-node"
    entry["identity"] = ["glm-5.3-flash", "glm-5.3-flash-h200-x8-mtp3", "rhoai", "3.6"]
    entry["artifacts"] = [{"body": glm.decode(), "sha256": digest(glm)[7:]}]
    candidate = discover(
        data, reader, Selection(recipe=entry["identity"][1], project="chat", domainSizes=[8])
    )
    assert candidate["source"]["network"]["transport"] == "none"
    assert "network" not in candidate["site"]
    assert all(path.startswith("/api/v1/nodes?") for path in reader.calls)


def test_complete_pool_requires_explicit_pin_and_rechecks_drift(pool):
    reader, profile = pool
    before = deepcopy(profile)
    review = inspect(reader, profile)
    assert review["classes"][0]["nodes"] == 2
    assert review["nodeFloor"] == {
        "gpuUnits": 8,
        "allocatableMilliCPU": 32500,
        "allocatableBytes": 512 * 1024**3,
    }
    assert review["resourceFloor"] == {"nvidia.com/roce": 1}
    assert len(review["attachments"]) == 8
    assert "private-" not in json.dumps(review)
    assert "manifest" not in adapt(SOURCE, profile, reader=reader)
    reader.nodes.reverse()
    reader.nads.reverse()
    approved = [review["revision"]]
    rendered = adapt(SOURCE, profile, reader=reader, approved=approved)
    assert rendered["manifest"] == load_yaml((ROOT / "janus-shared-rdma.yaml").read_bytes())
    assert "private-" not in json.dumps(rendered)
    assert profile == before
    reader.nads[0]["spec"]["config"] = json.dumps(
        {"plugins": [{"type": "host-device", "pciBusID": "0000:ff:00.0"}]}
    )
    stale = adapt(SOURCE, profile, reader=reader, approved=approved)
    assert "manifest" not in stale
    assert "unapproved_revision" in {r["code"] for r in stale["compatibility"]["reasons"]}


@pytest.mark.parametrize(
    "case,code",
    [
        ("empty", "insufficient_nodes"),
        ("short", "insufficient_nodes"),
        ("unready", "missing_evidence"),
        ("no-roce", "insufficient_network_units"),
        ("small", "insufficient_memory"),
        ("shared", "sharing_mode"),
        ("partial", "missing_evidence"),
        ("mismatch", "accelerator_variant"),
        ("nad", "missing_binding"),
        ("writer", "duplicate_writer"),
        ("alias", "missing_binding"),
    ],
)
def test_approval_cannot_override_blockers(pool, case, code):
    reader, p = pool
    n = reader.nodes[-1]
    labels = n["metadata"]["labels"]
    if case == "empty":
        reader.nodes.clear()
    if case == "short":
        reader.nodes.pop()
    if case == "unready":
        n["spec"] = {"unschedulable": True}
    if case == "no-roce":
        del n["status"]["allocatable"]["nvidia.com/roce"]
    if case == "small":
        n["status"]["allocatable"]["memory"] = "511Gi"
    if case == "shared":
        labels["nvidia.com/gpu.sharing-strategy"] = "time-slicing"
    if case == "partial":
        del labels["nvidia.com/mig.config.state"]
    if case == "mismatch":
        labels["nvidia.com/gpu.product"] = "NVIDIA-H100"
    if case == "nad":
        reader.nads.pop()
    if case == "writer":
        reader.nads[0]["metadata"]["annotations"] = {
            "k8s.v1.cni.cncf.io/resourceName": "nvidia.com/roce"
        }
    if case == "alias":
        reader.nads[0]["spec"] = reader.nads[1]["spec"]
    result = adapt(SOURCE, p, reader=reader, approved=[inspect(reader, p)["revision"]])
    assert code in {r["code"] for r in result["compatibility"]["reasons"]}
    assert {"manifest", "diff", "manifestDigest"}.isdisjoint(result)


def test_partial_list_and_denial_do_not_fall_back(pool, monkeypatch):
    reader, p = pool
    reader.version = "42"
    with pytest.raises(InventoryError, match="incomplete_list"):
        adapt(SOURCE, p, reader=reader)
    import subprocess

    def denied(command, **kwargs):
        assert command[3:5] == ["get", "--raw"]
        raise subprocess.CalledProcessError(1, command, stderr=b"Forbidden: private data")

    monkeypatch.setattr(subprocess, "run", denied)
    with pytest.raises(InventoryError, match="^forbidden$"):
        adapt(SOURCE, p, reader=Kubernetes(Path("unused")))


def test_legacy_validator_is_diagnostic_not_authority():
    summary = report_summary(
        {
            "status": "READY",
            "nodes": [
                {
                    "node": "private-name",
                    "timestamp": "2026-12-17T12:00:00Z",
                    "results": [
                        {
                            "name": "gpu_nic_topology",
                            "details": {
                                "gpu_count": 8,
                                "nic_count": 8,
                                "gpu_list": [{"pci_addr": "private-device"}],
                            },
                        }
                    ],
                }
            ],
        }
    )
    assert summary["binding"] == "unverified"
    assert summary["records"][0]["nicCount"] == 8
    assert "private" not in json.dumps(summary)


def test_running_preview_reloads_approval(pool, tmp_path, monkeypatch):
    from inference_hardware_adapter.approvals import ApprovalStore
    from inference_hardware_adapter.documents import StaticBinding
    from inference_hardware_adapter.playbooks import build_reviews

    reader, profile = pool
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    store = ApprovalStore(tmp_path / "cluster")
    binding = StaticBinding.model_validate(profile)
    revision = inspect(reader, profile)["revision"]
    monkeypatch.setattr(
        "inference_hardware_adapter.playbooks._resolve", lambda *_: (SOURCE, "hash")
    )
    entry = {
        "identity": ["kimi", binding.source.recipe, "rhoai", "3.6"],
        "id": "kimi",
        "artifacts": [{"sha256": binding.source.artifactDigest[7:]}],
    }

    def refresh():
        result = build_reviews({"entries": [entry]}, [profile], reader=reader, store=store)
        return result["entries"]["kimi"]["reviews"][binding.site.nodeType]

    assert "manifest" not in refresh()
    store.write(binding, revision, "approved")
    assert refresh()["manifest"] == load_yaml((ROOT / "janus-shared-rdma.yaml").read_bytes())
    store.write(binding, revision, "revoked")
    assert "manifest" not in refresh()


def test_replacement_node_invalidates_pin(pool):
    reader, p = pool
    revision = inspect(reader, p)["revision"]
    reader.nodes[0]["metadata"]["uid"] = "replacement"
    result = adapt(SOURCE, p, reader=reader, approved=[revision])
    assert "manifest" not in result
    assert result["compatibility"]["decision"] == "indeterminate"


def test_cli_approval_survives_restart_and_revocation_wins(pool, tmp_path, monkeypatch, capsys):
    from inference_hardware_adapter import cli
    from inference_hardware_adapter.approvals import ApprovalStore

    reader, profile = pool
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "Kubernetes", lambda *_: reader)
    args = ["--kubeconfig", str(tmp_path / "cluster"), "--profile", str(ROOT / "site.yaml")]
    check = ["check", str(ROOT / "reference.yaml"), *args]
    assert cli.main(check) == 1
    capsys.readouterr()
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    assert cli.main(["approve", *args]) == 0
    capsys.readouterr()
    saved = next(tmp_path.rglob("*.json"))
    assert saved.stat().st_mode & 0o777 == 0o600
    assert "private-" not in saved.read_text()
    revision = json.loads(saved.read_text())["revision"]
    assert cli.main(check) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "compatible_with_warnings"
    assert ApprovalStore(tmp_path / "other").revisions(profile, []) == []
    reader.nodes[0]["metadata"]["uid"] = "another"
    assert cli.main(check) == 1
    capsys.readouterr()
    assert cli.main(["inventory", *args]) == 0
    assert json.loads(capsys.readouterr().out)["pools"][0]["localApproval"]["state"] == "stale"
    assert cli.main(["approve", *args, "--revision", revision]) == 2
    reader.nodes[0]["metadata"]["uid"] = "private-node-0"
    assert cli.main(["revoke", *args]) == 0
    assert cli.main([*check, "--approved-revision", revision]) == 1
    assert json.loads(saved.read_text())["state"] == "revoked"


@pytest.mark.parametrize("case", ["decline", "empty", "drift", "blocked"])
def test_review_refuses_to_save_without_current_consent(pool, tmp_path, monkeypatch, case):
    from inference_hardware_adapter.approvals import ApprovalStore, review

    reader, profile = pool
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    store = ApprovalStore(tmp_path / "cluster")
    if case == "blocked":
        reader.nads.pop()

    def decide(_):
        if case == "drift":
            reader.nodes[1]["metadata"]["uid"] = "replacement"
            return "yes"
        return "n" if case == "decline" else ""

    monkeypatch.setattr("builtins.input", decide)
    if case in ("drift", "blocked"):
        with pytest.raises(InventoryError):
            review(reader, store, profile)
    else:
        assert review(reader, store, profile) is None
    assert not list(tmp_path.rglob("*.json"))


def test_non_networked_recipe_never_lists_nads(pool):
    reader, p = pool
    p["source"]["network"] = {"transport": "none"}
    reader.nads.clear()
    review = inspect(reader, p)
    assert not review["attachments"] and not review["resourceFloor"]
    assert all(path.startswith("/api/v1/nodes?") for path in reader.calls)


@pytest.fixture
def shared_cluster(class_inputs, monkeypatch):
    from types import SimpleNamespace
    from subprocess import CalledProcessError

    reader, rows, _, _ = class_inputs
    reader.kubeconfig = "test"
    reader.executable = "oc"
    objects = {}
    for obj in yaml.safe_load_all((ROOT.parents[2] / "deploy/shared/configmaps.yaml").read_text()):
        name = obj["metadata"]["name"]
        obj["metadata"].update(namespace="test", resourceVersion="1", uid="private-" + name)
        objects[name] = obj
    original = reader.get
    calls = []

    def get(path):
        calls.append(path)
        if path.startswith("/api/v1/namespaces/test/configmaps/"):
            return deepcopy(objects[path.split("/")[-1]])
        return original(path)

    def replace(cmd, *, input, **kwargs):
        assert "replace" in cmd
        obj = json.loads(input)
        name = obj["metadata"]["name"]
        assert name in ("iha-inventory", "iha-catalog")
        calls.append("replace " + name)
        rv = objects[name]["metadata"]["resourceVersion"]
        if rv != obj["metadata"]["resourceVersion"]:
            raise CalledProcessError(1, cmd, stderr=b"Conflict")
        obj["metadata"]["resourceVersion"] = str(int(rv) + 1)
        objects[name] = obj
        return SimpleNamespace(stdout=json.dumps(obj).encode())

    reader.get = get
    monkeypatch.setattr("inference_hardware_adapter.shared.subprocess.run", replace)

    def edit(bindings):
        obj = objects["iha-staged"]
        raw = load_yaml(obj["data"]["bindings.yaml"].encode())
        raw["bindings"] = bindings
        obj["data"]["bindings.yaml"] = "# operator comments stay here\n" + yaml.safe_dump(
            raw, sort_keys=False
        )
        obj["metadata"]["resourceVersion"] = str(int(obj["metadata"]["resourceVersion"]) + 1)

    return SharedInventory(reader, "test"), rows, objects, edit, calls


def test_infrastructure_is_advisory_until_staged(shared_cluster):
    service, rows, _, edit, _ = shared_cluster
    reader = service.reader
    for n in reader.nodes:
        n["metadata"]["labels"]["node.kubernetes.io/instance-type"] = "sku-8"
    (original,) = service.refresh(rows)["classes"]
    assert original["infrastructure"] is None
    binding = dict(name="pool-a", classId=original["classId"], formFactor="SXM")
    edit([binding])
    service.apply(service.review()["revision"])
    previous = service.catalog()
    for n in reader.nodes:
        n["spec"] = {"providerID": "ibm://private-region/private-vm"}
    (observed,) = service.refresh()["classes"]
    assert observed["infrastructureEvidence"]["platformLookup"] == "forbidden"
    assert observed["infrastructure"] == dict(
        provider="ibmcloud", instanceType="sku-8", virtualization="virtual-machine"
    )
    assert observed["revision"] == original["revision"]
    assert service.catalog() == previous
    reader.platform = "IBMCloud"
    edit([dict(binding, infrastructure={"provider": "ibmcloud"})])
    review = service.review()
    assert len(review["classes"][0]["infrastructureEvidence"]["sources"]) == 2
    assert review["changes"][0]["action"] == "edit"
    service.apply(review["revision"])
    published = service.catalog()
    assert published["nodeTypes"] == [
        dict(
            name="pool-a",
            nodeSelector=original["selector"],
            infrastructure=observed["infrastructure"],
        )
    ]
    assert "private-" not in json.dumps([review, published])
    assert published["metadata"] != previous["metadata"]
    assert service.match(matching_catalog())["withheld"] == []
    reader.nodes[0]["spec"]["providerID"] = "aws:///private-zone/private-vm"
    assert service.review()["classes"][0]["infrastructureEvidence"]["status"] == "conflict"
    assert service.refresh()["withheld"] == ["pool-a"]
    assert service.catalog()["nodeTypes"] == []


def test_platform_fallback_and_untrusted_schemes(class_inputs):
    reader, rows, _, _ = class_inputs
    reader.platform = "AWS"
    (candidate,) = discover_classes(reader, rows)["classes"]
    assert candidate["infrastructure"]["provider"] == "aws"
    reader.nodes[0]["spec"] = {"providerID": "private-company://private-identifier"}
    (candidate,) = discover_classes(reader, rows)["classes"]
    assert candidate["infrastructure"] is None
    assert "private-" not in json.dumps(candidate)


def test_shared_stage_is_not_overwritten_or_published_by_refresh(shared_cluster):
    service, rows, objects, edit, calls = shared_cluster
    (c,) = service.refresh(rows)["classes"]
    binding = dict(name="pool-a", classId=c["classId"], formFactor="SXM")
    edit([binding])
    old = service.review()
    assert service.catalog()["nodeTypes"] == []
    edit([dict(binding, name="renamed")])
    with pytest.raises(InventoryError, match="revision_changed"):
        service.apply(old["revision"])
    review = service.review()
    assert review["changes"][0]["action"] == "add"
    assert service.apply(review["revision"]) == {"published": ["renamed"]}
    other = SharedInventory(service.reader, "test")
    calls.clear()
    catalog = other.catalog()
    assert calls == ["/api/v1/namespaces/test/configmaps/iha-catalog"]
    assert catalog["nodeTypes"] == [dict(name="renamed", nodeSelector=c["selector"])]
    assert "private-" not in json.dumps(catalog) and "classId" not in json.dumps(catalog)
    edit([binding])
    draft = deepcopy(objects["iha-staged"])
    assert [c["action"] for c in service.review()["changes"]] == ["add", "remove"]
    rows[0]["observedAt"] = "2026-12-19T01:00:00Z"
    assert other.refresh(rows)["published"] == ["renamed"]
    assert objects["iha-staged"] == draft
    assert other.match(matching_catalog())["classes"][0]["nodeType"] == "renamed"
    rows[0]["stack"] = {"kernel": "changed"}
    assert other.refresh(rows)["withheld"] == ["renamed"]
    assert objects["iha-staged"] == draft
    assert other.catalog()["nodeTypes"] == []
    assert any(c["previous"] and not c["previous"]["active"] for c in other.review()["changes"])
    rows[0].pop("stack")
    assert other.refresh(rows)["published"] == []
    other.apply(other.review()["revision"])
    edit([])
    assert other.refresh()["published"] == ["pool-a"]
    assert other.apply(other.review()["revision"]) == {"published": []}


def test_alpha5_gpu_approval_can_be_rekeyed_before_network_rollout(shared_cluster):
    service, rows, _, edit, _ = shared_cluster
    # Captured with the Alpha 5 implementation against this fixture.
    old_id = "sha256:f99f75474f41edcd27d2374cbe8d791c1f5bedf0dca35f07e04117c0b92c93c0"
    old_pin = "sha256:f681fc4c7145be5f84465d47e1fdd23c5733f2236a319ae533a916eb1f3f14f8"
    (c,) = service.refresh(rows)["classes"]
    binding = dict(name="pool", classId=old_id, formFactor="SXM")
    edit([binding])
    review = service.review()
    assert review["changes"][0]["revision"] == old_pin
    service.apply(review["revision"])
    assert service.export_capabilities()["classes"][0]["decisionId"] == old_pin
    change = service.review()["changes"][0]
    assert change["verifiedLegacyGpu"] and change["replacementClassId"] == c["classId"]
    edit([binding, dict(binding, name="duplicate", classId=c["classId"])])
    with pytest.raises(InventoryError, match="ambiguous_published_binding"):
        service.review()
    edit([dict(binding, classId=c["classId"])])
    service.apply(service.review()["revision"])
    rows[0]["ports"].clear()
    assert service.refresh(rows)["published"] == ["pool"]


def test_gpu_approval_survives_rolling_network_enablement_and_nad_drift(shared_cluster):
    service, rows, objects, edit, _ = shared_cluster
    nodes = service.reader.nodes
    for n in nodes:
        del n["status"]["allocatable"]["nvidia.com/roce"]
    (c,) = service.refresh([dict(r, ports=[]) for r in rows])["classes"]
    binding = dict(name="pool", classId=c["classId"], formFactor="SXM")
    edit([binding])
    service.apply(service.review()["revision"])
    original = service.catalog()
    gpu = service.export_capabilities()["classes"][0]["decisionId"]
    network = dict(
        project="kimi-k3",
        fabricGroup="fabric-a",
        resource="nvidia.com/roce",
        unitsPerPod=1,
        allToAll=True,
        nads=[n["metadata"]["name"] for n in service.reader.nads],
    )
    edit([dict(binding, sharedRoce=network)])
    nodes[0]["status"]["allocatable"]["nvidia.com/roce"] = "1"
    report = service.refresh([rows[0], dict(rows[1], ports=[])])
    assert report["published"] == ["pool"] and service.catalog() == original
    assert "insufficient_shared_units" in service.review()["changes"][0]["blockers"]
    with pytest.raises(InventoryError, match="binding_has_blockers"):
        service.apply(service.review()["revision"])
    nodes[1]["status"]["allocatable"]["nvidia.com/roce"] = "1"
    service.refresh(rows)
    assert service.catalog() == original
    assert service.export_capabilities()["classes"][0]["network"] is None
    review = service.review()
    assert review["changes"][0]["retainsGpuApproval"]
    service.apply(review["revision"])
    live = service.export_capabilities()["classes"][0]
    assert live["network"]["mode"] == "shared" and live["decisionId"] != gpu
    assert service.review()["changes"][0]["previous"]["gpuApproval"]["revision"] == gpu

    nad = service.reader.nads.pop()
    data = matching_catalog()
    args = dict(project="kimi-k3", node_type="pool")
    assert "manifest" in service.render(data, recipe="single", expected_revision=gpu, **args)
    multi = data["entries"][0]["identity"][1]
    assert "manifest" not in service.render(data, recipe=multi, replay_ports=8, **args)
    with pytest.raises(InventoryError, match="revision_changed"):
        service.render(data, recipe=multi, expected_revision=live["decisionId"], **args)
    result = service.refresh()
    assert result["networkWithheld"]["pool"] and result["published"] == ["pool"]
    service.reader.nads.append(nad)
    assert service.refresh()["networkWithheld"]["pool"]
    assert service.export_capabilities()["classes"][0]["network"] is None
    assert service.review()["changes"][0]["action"] == "restore"
    service.apply(service.review()["revision"])
    assert service.export_capabilities()["classes"][0]["network"]["mode"] == "shared"
    rows[0]["gpus"][0]["bdf"] = "0000:ff:00.0"
    assert service.refresh(rows)["withheld"] == ["pool"]


def test_dra_cutover_requires_explicit_current_review_and_drops_prior_consent(shared_cluster):
    service, rows, objects, edit, _ = shared_cluster
    (c,) = service.refresh(rows)["classes"]
    base = dict(name="pool", classId=c["classId"], formFactor="SXM")
    edit([base])
    service.apply(service.review()["revision"])
    original = service.catalog()
    fabric = dict(project="kimi-k3", fabricGroup="fabric-a", allToAll=True)
    edit([dict(base, name="renamed", compositeRoce=fabric)])
    review = service.review()
    assert any(c.get("draMigration") for c in review["changes"])
    with pytest.raises(InventoryError, match="dra_migration_requires_reapproval"):
        service.apply(review["revision"])
    assert service.catalog() == original
    for node in service.reader.nodes:
        del node["status"]["allocatable"]["nvidia.com/gpu"]
    with pytest.raises(InventoryError, match="revision_changed"):
        service.apply(review["revision"], approve_dra_migration=True)
    assert service.refresh()["withheld"] == ["pool"]
    service.apply(service.review()["revision"], approve_dra_migration=True)
    paired = service.export_capabilities()["classes"][0]
    assert paired["network"]["mode"] == "composite" and paired["gpuResource"] is None
    assert "gpuApproval" not in service.review()["changes"][0]["previous"]
    for node in service.reader.nodes:
        node["status"]["allocatable"]["nvidia.com/gpu"] = "8"
    assert service.refresh()["withheld"] == ["renamed"]
    edit([base])
    with pytest.raises(InventoryError, match="dra_migration_requires_reapproval"):
        service.apply(service.review()["revision"])
    service.apply(service.review()["revision"], approve_dra_migration=True)
    assert service.export_capabilities()["classes"][0]["network"] is None


def test_cli_shared_to_dra_cutover(approved_roce, shared_cluster, monkeypatch, capsys):
    from inference_hardware_adapter import cli

    service, _, args, _, _ = approved_roce
    _, _, _, edit, _ = shared_cluster
    previous = service.review()["changes"][0]["previous"]["binding"]
    fabric = {k: previous["sharedRoce"][k] for k in ("project", "fabricGroup", "allToAll")}
    edit(
        [
            dict(
                name=args["node_type"],
                classId=previous["classId"],
                formFactor="SXM",
                compositeRoce=fabric,
            )
        ]
    )
    monkeypatch.setattr(cli, "Kubernetes", lambda *a: service.reader)
    flags = ["--kubeconfig", "fake", "--namespace", "test"]
    assert cli.main(["shared", "review", *flags]) == 0
    review = yaml.safe_load(capsys.readouterr().out)
    assert review["changes"][0]["draMigration"]
    apply = ["shared", "apply", *flags, "--revision", review["revision"]]
    with pytest.raises(SystemExit):
        cli.main(apply)
    assert "dra_migration_requires_reapproval" in capsys.readouterr().err
    assert service.export_capabilities()["classes"][0]["network"]["mode"] == "shared"
    assert cli.main([*apply, "--approve-dra-migration"]) == 0
    assert service.export_capabilities()["classes"][0]["network"]["mode"] == "composite"


def test_shared_policy_pin_ignores_unselected_dra_offer_but_checks_resource(
    shared_cluster, class_inputs
):
    service, rows, _, edit, _ = shared_cluster
    _, _, slices, _ = class_inputs
    (c,) = service.refresh(rows)["classes"]
    net = dict(
        project="kimi-k3",
        fabricGroup="fabric-a",
        resource="nvidia.com/roce",
        unitsPerPod=1,
        allToAll=True,
        nads=[n["metadata"]["name"] for n in service.reader.nads],
    )
    edit([dict(name="pool", classId=c["classId"], formFactor="SXM", sharedRoce=net)])
    service.apply(service.review()["revision"])
    before = service.catalog()
    slices.pop()
    rows[0]["ports"].append(dict(rows[0]["ports"][0], bdf="0000:ff:00.0"))
    assert service.refresh(rows)["published"] == ["pool"]
    assert service.catalog() == before
    assert (
        service.render(
            matching_catalog(),
            recipe=matching_catalog()["entries"][0]["identity"][1],
            node_type="pool",
            project="kimi-k3",
            replay_ports=8,
        )["strategy"]
        == "shared-roce"
    )
    service.reader.pools[0]["selectors"] = {"drivers": ["mlx5_core"]}
    assert service.refresh()["withheld"] == ["pool"]


@pytest.mark.parametrize("attested", [None, False, True])
def test_shared_network_pins_and_invalid_draft(shared_cluster, attested):
    service, rows, objects, edit, _ = shared_cluster
    (c,) = service.refresh(rows)["classes"]
    net = dict(
        project="kimi-k3",
        resource="nvidia.com/roce",
        fabricGroup="fabric-a",
        unitsPerPod=1,
        nads=[n["metadata"]["name"] for n in service.reader.nads],
        allToAll=False,
    )
    if attested is not None:
        net["exclusivePorts"] = attested
    binding = dict(name="pool-a", classId=c["classId"], formFactor="SXM", sharedRoce=net)
    edit([binding])
    denied = service.review()
    assert "unconfirmed_fabric" in denied["changes"][0]["blockers"]
    with pytest.raises(InventoryError, match="binding_has_blockers"):
        service.apply(denied["revision"])
    net["allToAll"] = True
    edit([binding])
    review = service.review()
    (change,) = review["changes"]
    assert not change["blockers"]
    assert [w["code"] for w in change.get("warnings", [])] == (
        [] if attested else ["external_nic_coordination"]
    )
    assert change["proposed"]["sharedRoce"]["unitsPerPod"] == 1
    assert service.apply(review["revision"]) == {"published": ["pool-a"]}
    assert service.review()["changes"][0]["action"] == "unchanged"
    objects["iha-staged"]["data"]["bindings.yaml"] = "invalid: ["
    with pytest.raises(ValueError):
        service.review()
    assert service.refresh()["published"] == ["pool-a"]
    service.reader.nads[0]["metadata"]["uid"] = "replacement"
    report = service.match(matching_catalog())
    assert not report["classes"] and report["withheld"] == ["pool-a"]
    assert service.refresh()["withheld"] == ["pool-a"]
    assert objects["iha-staged"]["data"]["bindings.yaml"] == "invalid: ["


@pytest.fixture
def approved_roce(shared_cluster):
    service, rows, objects, edit, calls = shared_cluster
    (c,) = service.refresh(rows)["classes"]
    net = dict(
        project="kimi-k3",
        resource="nvidia.com/roce",
        fabricGroup="fabric-a",
        unitsPerPod=1,
        nads=[n["metadata"]["name"] for n in service.reader.nads],
        allToAll=True,
    )
    binding = dict(name="h200-8-roce", classId=c["classId"], formFactor="SXM", sharedRoce=net)
    edit([binding])
    service.apply(service.review()["revision"])
    # Even a syntactically valid, different draft must never influence a render.
    edit([dict(binding, sharedRoce=dict(net, nads=net["nads"][::-1]))])
    calls.clear()
    data = matching_catalog()
    args = dict(
        node_type=binding["name"], project=net["project"], recipe=data["entries"][0]["identity"][1]
    )
    return service, data, args, objects, calls


def test_project_match_and_bound_render_use_exact_applied_mapping(approved_roce):
    service, data, args, _, calls = approved_roce
    unscoped = service.match(data)
    assert "missing_binding" in {r["code"] for r in unscoped["classes"][0]["entries"][0]["reasons"]}
    match = service.match(data, project=args["project"])
    (group,) = match["classes"]
    entry = group["entries"][0]
    assert entry["decision"] == "indeterminate"
    assert {r["code"] for r in entry["reasons"]} == {
        "missing_reference_network",
        "external_nic_coordination",
    }
    assert "manifest" not in service.render(data, **args)
    replay = service.render(data, **args, replay_ports=8, expected_revision=group["decisionId"])
    assert replay["strategy"] == "shared-roce"
    assert replay["inputs"]["binding"] == group["decisionId"]
    assert replay["inputs"]["publication"] == match["publicationRevision"]
    expected = load_yaml((ROOT / "janus-shared-rdma.yaml").read_bytes())
    for key in ("template", "worker"):
        expected["spec"][key]["nodeSelector"] = service.catalog()["nodeTypes"][0]["nodeSelector"]
    assert replay["manifest"] == expected
    assert "private-" not in json.dumps(replay)
    assert all("iha-staged" not in c and not c.startswith("replace ") for c in calls)
    single = service.render(data, recipe="single", node_type=args["node_type"], project="chat")
    assert single["strategy"] == "standard-gpu"
    assert "roce" not in json.dumps(single["manifest"])
    assert single["manifest"]["metadata"]["namespace"] == "chat"


ZONE = "topology.kubernetes.io/zone"


def _zones(reader):
    for node, zone in zip(reader.nodes, ("a", "b")):
        node["metadata"]["labels"].update({ZONE: zone, "rack": "gpu"})


def test_selector_subset_and_same_size_drift(approved_roce):
    service, data, args, _, calls = approved_roce
    _zones(service.reader)
    selector = {ZONE: "a"}
    match = service.match(data, project="kimi-k3", node_selector=selector)
    (group,) = match["classes"]
    multi, single = group["entries"]
    assert multi["decision"] == "incompatible"
    assert "insufficient_nodes" in {r["code"] for r in multi["reasons"]}
    assert single["decision"] == "compatible"
    assert single["placement"]["aggregate"]["eligibleNodes"] == 1
    assert "private-" not in json.dumps(match)
    assert (
        len([p for p in calls if p.startswith("/api/v1/nodes?") and "labelSelector" not in p]) == 1
    )
    pin = single["placementRevision"]
    single_args = dict(args, recipe="single", node_selector=selector)
    result = service.render(data, **single_args, expected_placement=pin)
    assert result["inputs"]["placement"] == pin
    approved = service.catalog()["nodeTypes"][0]["nodeSelector"]
    assert result["manifest"]["spec"]["template"]["nodeSelector"] == {**approved, **selector}
    assert ZONE not in approved
    for node, zone in zip(service.reader.nodes, ("b", "a")):
        node["metadata"]["labels"][ZONE] = zone
    with pytest.raises(InventoryError, match="placement_revision_changed"):
        service.render(data, **single_args, expected_placement=pin)
    updated = service.render(data, **single_args)
    assert updated["inputs"]["binding"] == result["inputs"]["binding"]
    assert updated["manifestDigest"] == result["manifestDigest"]
    assert (
        updated["compatibility"]["evaluatedRevision"]
        != result["compatibility"]["evaluatedRevision"]
    )


def test_partial_overlap_superset_and_selector_errors(approved_roce):
    service, data, args, _, _ = approved_roce
    _zones(service.reader)
    service.reader.outside = [
        dict(metadata=dict(uid="private-outside", labels={ZONE: "b", "rack": "gpu"}))
    ]

    def render(terms):
        return service.render(data, **dict(args, recipe="single"), node_selector=terms)

    partial = render({ZONE: "b"})
    assert partial["compatibility"]["decision"] == "compatible_with_warnings"
    assert [r["code"] for r in partial["compatibility"]["reasons"]] == ["selector_partial_overlap"]
    assert partial["compatibility"]["placement"]["aggregate"]["eligibleNodes"] == 1
    pool = service.catalog()["nodeTypes"][0]["nodeSelector"]
    assert partial["manifest"]["spec"]["template"]["nodeSelector"] == {**pool, ZONE: "b"}
    for terms in ({}, pool, {"rack": "gpu"}, {"nvidia.com/gpu.product": "NVIDIA-H200"}):
        result = render(terms)
        assert result["compatibility"]["decision"] == "compatible"
        assert result["manifest"]["spec"]["template"]["nodeSelector"] == {**pool, **terms}
    for terms, code in [
        ({ZONE: "other"}, "selector_no_overlap"),
        ({"nvidia.com/gpu.count": "4"}, "selector_conflict"),
    ]:
        result = render(terms)
        assert "manifest" not in result
        assert result["compatibility"]["decision"] == "incompatible"
        assert result["compatibility"]["reasons"][0]["code"] == code
    service.reader.deny_labels = True
    unavailable = render({ZONE: "a"})
    assert "manifest" not in unavailable
    assert unavailable["compatibility"]["decision"] == "indeterminate"
    assert unavailable["compatibility"]["reasons"][0]["code"] == "selector_unresolved"


def test_selector_spanning_classes_never_combines_nodes(shared_cluster):
    service, rows, _, edit, _ = shared_cluster
    for i, node in enumerate(service.reader.nodes):
        node["metadata"]["labels"].update(
            {"node.kubernetes.io/instance-type": f"type-{i}", ZONE: "same"}
        )
    classes = service.refresh(rows)["classes"]
    edit(
        [
            dict(name=c["hardware"]["instanceType"], classId=c["classId"], formFactor="SXM")
            for c in classes
        ]
    )
    service.apply(service.review()["revision"])
    result = service.match(matching_catalog(), project="kimi-k3", node_selector={ZONE: "same"})
    assert len(result["classes"]) == 2
    for group in result["classes"]:
        multi, single = group["entries"]
        assert multi["decision"] == "incompatible" and any(
            r["code"] == "insufficient_nodes" for r in multi["reasons"]
        )
        assert single["decision"] == "compatible"
        placement = single["placement"]["aggregate"]
        assert placement["eligibleNodes"] == 1
        assert placement["nodeSelector"]["node.kubernetes.io/instance-type"] == group["nodeType"]


def test_role_selectors_and_original_recipe_placement(approved_roce):
    service, data, args, _, _ = approved_roce
    _zones(service.reader)
    entry = data["entries"][0]
    manifest = load_yaml(SOURCE)
    manifest["spec"]["template"]["nodeSelector"] = {ZONE: "a"}
    body = yaml.safe_dump(manifest)
    entry["artifacts"] = [dict(body=body, sha256=digest(body.encode())[7:])]

    def render(terms):
        return service.render(data, **args, replay_ports=8, role_selectors=terms)

    result = render({"worker": {ZONE: "b"}})
    assert result["manifest"]["spec"]["template"]["nodeSelector"][ZONE] == "a"
    assert result["manifest"]["spec"]["worker"]["nodeSelector"][ZONE] == "b"
    for roles, code in [
        ({"worker": {ZONE: "a"}}, "insufficient_nodes"),
        ({"leader": {ZONE: "b"}}, "selector_conflict"),
        ({"aggregate": {ZONE: "b"}}, "unsupported_placement_role"),
    ]:
        result = render(roles)
        assert "manifest" not in result
        assert code in {r["code"] for r in result["compatibility"]["reasons"]}


REQUIRED = "requiredDuringSchedulingIgnoredDuringExecution"


def _expr(key, operator, *values):
    return dict(key=key, operator=operator, values=list(values))


def _required(*branches):
    return dict(nodeSelectorTerms=[dict(matchExpressions=branch) for branch in branches])


def test_required_affinity_combines_recipe_common_and_role(approved_roce, capsys):
    from inference_hardware_adapter.cli import _print_render

    service, data, args, _, _ = approved_roce
    _zones(service.reader)
    entry = data["entries"][0]
    manifest = load_yaml(SOURCE)
    recipe = _required([_expr(ZONE, "In", "a")], [_expr("other", "Exists")])
    manifest["spec"]["template"]["affinity"] = {"nodeAffinity": {REQUIRED: recipe}}
    body = yaml.safe_dump(manifest)
    entry["artifacts"] = [dict(body=body, sha256=digest(body.encode())[7:])]
    common = _required(
        [_expr(ZONE, "In", "a", "b"), _expr("maintenance", "DoesNotExist")],
        [_expr("rack", "In", "gpu")],
    )
    roles = {
        "leader": _required([_expr("rack", "Exists")]),
        "worker": _required([_expr(ZONE, "NotIn", "a")]),
    }
    options = dict(required_affinity=common, role_affinities=roles, node_selector={"rack": "gpu"})
    multi = service.match(data, project=args["project"], **options)["classes"][0]["entries"][0]
    pin = multi["placementRevision"]
    result = service.render(data, **args, replay_ports=8, expected_placement=pin, **options)
    assert result["inputs"]["placement"] == pin
    assert [r["eligibleNodes"] for r in multi["placement"].values()] == [1, 1]
    spec = result["manifest"]["spec"]
    approved = service.catalog()["nodeTypes"][0]["nodeSelector"]
    for key, role in (("template", "leader"), ("worker", "worker")):
        assert spec[key]["nodeSelector"] == {**approved, "rack": "gpu"}
        terms = spec[key]["affinity"]["nodeAffinity"][REQUIRED]["nodeSelectorTerms"]
        role_expr = roles[role]["nodeSelectorTerms"][0]["matchExpressions"]
        source = recipe["nodeSelectorTerms"] if role == "leader" else [{"matchExpressions": []}]
        assert terms == [
            {
                "matchExpressions": original["matchExpressions"]
                + branch["matchExpressions"]
                + role_expr
            }
            for original in source
            for branch in common["nodeSelectorTerms"]
        ]
    _print_render(result, "yaml")
    assert load_yaml(capsys.readouterr().out.encode()) == result["manifest"]
    roles["worker"] = _required([_expr(ZONE, "In", "b")])
    with pytest.raises(InventoryError, match="placement_revision_changed"):
        service.render(data, **args, replay_ports=8, expected_placement=pin, **options)
    roles["worker"] = _required([_expr(ZONE, "In", "a")])
    blocked = service.render(data, **args, replay_ports=8, **options)
    assert "manifest" not in blocked
    assert "insufficient_nodes" in {r["code"] for r in blocked["compatibility"]["reasons"]}


def test_required_affinity_operators_and_membership(approved_roce):
    service, data, args, _, _ = approved_roce
    _zones(service.reader)
    a, b = [node["metadata"]["labels"] for node in service.reader.nodes]
    a.update(rank="10", reserved="")
    b.update(rank="fast")
    service.reader.outside = [
        dict(metadata=dict(uid="private-other", labels={ZONE: "a", "rank": "10"}))
    ]

    def render(rule, **kwargs):
        return service.render(data, **dict(args, recipe="single"), required_affinity=rule, **kwargs)

    numeric = _required(
        [_expr("rank", "Gt", "9"), _expr("rank", "Lt", "11")], [_expr("reserved", "Exists")]
    )
    result = render(numeric)
    assert result["compatibility"]["placement"]["aggregate"]["eligibleNodes"] == 1
    assert result["compatibility"]["reasons"][0]["code"] == "selector_partial_overlap"
    assert "private-" not in json.dumps(result)
    missing = _required([_expr("reserved", "NotIn", ""), _expr("reserved", "DoesNotExist")])
    assert render(missing)["compatibility"]["placement"]["aggregate"]["eligibleNodes"] == 1
    for rule in (
        _required([]),
        _required(
            [_expr(ZONE, "In", "a"), _expr("reserved", "DoesNotExist"), _expr("rack", "Exists")]
        ),
        _required([_expr("rank", "Gt", "10")]),
        _required([_expr("rank", "Lt", "10")]),
        _required([_expr("absent", "Exists")]),
        _required([_expr("absent", "In", "")]),
    ):
        rejected = render(rule)
        assert "manifest" not in rejected
        assert rejected["compatibility"]["decision"] == "incompatible"
    pin = result["inputs"]["placement"]
    a.pop("reserved")
    a["rank"], b["rank"] = "fast", "10"
    with pytest.raises(InventoryError, match="placement_revision_changed"):
        render(numeric, expected_placement=pin)
    service.reader.deny_labels = True
    assert render(numeric)["compatibility"]["decision"] == "indeterminate"


def test_affinity_invalid_and_unsupported_rules(approved_roce):
    service, data, args, _, _ = approved_roce
    for rule in (
        {"nodeSelectorTerms": []},
        {"nodeSelectorTerms": [{"matchFields": []}]},
        *(
            _required([expr])
            for expr in [
                _expr("bad key", "Exists"),
                _expr("x", "In"),
                _expr("x", "NotIn"),
                _expr("x", "Exists", "1"),
                _expr("x", "DoesNotExist", "1"),
                _expr("x", "Gt", "a"),
                _expr("x", "Gt", 1),
                _expr("x", "Lt", "1", "2"),
                _expr("x", "Gt", str(2**63)),
                _expr("x", "Equals", "a"),
            ]
        ),
    ):
        with pytest.raises(ValueError):
            service.match(data, required_affinity=rule)
    many = _required(*([_expr("rack", "Exists")] for _ in range(17)))
    blocked = service.render(
        data, **args, replay_ports=8, required_affinity=many, role_affinities={"worker": many}
    )
    assert "manifest" not in blocked
    assert "unsupported_affinity" in {r["code"] for r in blocked["compatibility"]["reasons"]}
    for affinity in (
        {"podAffinity": {}},
        {"nodeAffinity": {"preferredDuringSchedulingIgnoredDuringExecution": []}},
    ):
        manifest = load_yaml(SOURCE)
        manifest["spec"]["worker"]["affinity"] = affinity
        body = yaml.safe_dump(manifest)
        data["entries"][0]["artifacts"] = [dict(body=body, sha256=digest(body.encode())[7:])]
        blocked = service.render(data, **args, replay_ports=8)
        assert "manifest" not in blocked
        assert blocked["compatibility"]["decision"] == "unsupported"


def test_live_narrowing_uses_constrained_capacity_not_pool_floor(pool):
    reader, p = pool
    _zones(reader)
    reader.nodes[0]["status"]["allocatable"]["cpu"] = "1"
    reader.nodes[1]["status"]["allocatable"]["memory"] = "900Gi"
    manifest = load_yaml(SOURCE)
    manifest["spec"]["template"]["containers"][0]["resources"]["requests"]["cpu"] = "1"
    body = yaml.safe_dump(manifest).encode()
    p["source"]["artifactDigest"] = digest(body)
    rev = inspect(reader, p)["revision"]

    def result(leader, worker):
        return adapt(
            body,
            p,
            reader=reader,
            approved=[rev],
            role_selectors={"leader": {ZONE: leader}, "worker": {ZONE: worker}},
        )

    assert "manifest" in result("a", "b")
    bad = result("b", "a")
    assert "manifest" not in bad
    assert any(
        r["role"] == "worker" and r["code"] == "insufficient_cpu"
        for r in bad["compatibility"]["reasons"]
    )


def test_shared_render_never_guesses_or_falls_back(approved_roce):
    service, data, args, objects, _ = approved_roce
    wrong = service.render(data, **dict(args, project="other"), replay_ports=8)
    assert "manifest" not in wrong
    assert "project_mismatch" in {r["code"] for r in wrong["compatibility"]["reasons"]}
    with pytest.raises(InventoryError, match="revision_changed"):
        service.render(data, **args, expected_revision="old")
    with pytest.raises(InventoryError, match="missing_binding"):
        service.render(data, **dict(args, node_type="not-published"))
    with pytest.raises(InventoryError, match="expected_one"):
        service.render(dict(data, entries=data["entries"] * 2), **args)
    service.reader.release = "3.7.0"
    assert "manifest" not in service.render(data, **args, replay_ports=8)
    service.reader.release = "3.6.0"
    service.reader.nads[0]["metadata"]["uid"] = "replaced"
    with pytest.raises(InventoryError, match="binding_withheld"):
        service.render(data, **args, replay_ports=8)
    cm = objects["iha-catalog"]["data"]
    doc = yaml.safe_load(cm["catalog.yaml"])
    doc["metadata"]["revision"] = "sha256:" + "0" * 64
    cm["catalog.yaml"] = yaml.safe_dump(doc)
    with pytest.raises(InventoryError, match="publication_revision_mismatch"):
        service.render(data, **args, replay_ports=8)


@pytest.mark.parametrize("source_key", [PAIR, "nvidia.com/gpu"])
def test_driver_prepares_composite_without_multus_or_component_requests(shared_cluster, source_key):
    service, rows, _, edit, calls = shared_cluster
    # There is no device-plugin resource and no project NAD on this site.
    for node in service.reader.nodes:
        del node["status"]["allocatable"]["nvidia.com/gpu"]
    service.reader.nads.clear()
    (c,) = service.refresh(rows)["classes"]
    binding = dict(
        name="paired",
        classId=c["classId"],
        formFactor="SXM",
        compositeRoce=dict(project="kimi-k3", fabricGroup="fabric-a", allToAll=True),
    )
    edit([binding])
    review = service.review()
    assert not review["changes"][0]["blockers"]
    service.apply(review["revision"])
    assert service.refresh()["published"] == ["paired"]
    data = matching_catalog()
    entry = data["entries"][0]
    body = SOURCE.replace(PAIR.encode(), source_key.encode())
    entry["artifacts"] = [dict(body=body.decode(), sha256=digest(body)[7:])]
    facts = entry["hardware"]["data"]
    facts["network"].update(ports_per_node=8, link_speed_gbps=200)
    entry["compatibility_signature"]["hardware_sha256"] = digest(facts)[7:]
    report = service.match(data, project="kimi-k3")
    assert report["classes"][0]["entries"][0]["decision"] == "compatible"
    result = service.render(
        data, recipe=entry["identity"][1], project="kimi-k3", node_type="paired"
    )
    assert result["strategy"] == "composite-roce"
    expected = load_yaml(SOURCE)
    expected["metadata"]["namespace"] = "kimi-k3"
    for role in ("template", "worker"):
        expected["spec"][role]["nodeSelector"] = c["selector"]
    assert result["manifest"] == expected
    assert all("network-attachment-definitions" not in path for path in calls)
    assert not any(
        "external_nic_coordination" == r["code"] for r in result["compatibility"]["reasons"]
    )
    rows[1]["ports"][0]["state"] = "DOWN"
    assert service.refresh(rows)["withheld"] == ["paired"]


def test_composite_rejects_dual_binding_and_missing_pairs(shared_cluster):
    service, rows, _, edit, _ = shared_cluster
    for row in rows:
        row["ports"][0]["state"] = "DOWN"
    (c,) = service.refresh(rows)["classes"]
    fabric = dict(project="kimi-k3", fabricGroup="fabric-a", allToAll=True)
    binding = dict(name="paired", classId=c["classId"], formFactor="SXM", compositeRoce=fabric)
    edit([binding])
    review = service.review()
    assert "unverified_composite_pairs" in review["changes"][0]["blockers"]
    with pytest.raises(InventoryError, match="binding_has_blockers"):
        service.apply(review["revision"])
    edit(
        [
            dict(
                binding,
                sharedRoce=dict(fabric, resource="nvidia.com/roce", unitsPerPod=1, nads=["rail"]),
            )
        ]
    )
    with pytest.raises(ValueError, match="never both"):
        service.review()


def test_composite_offer_does_not_replace_missing_admin_network(shared_cluster):
    service, rows, _, edit, _ = shared_cluster
    (candidate,) = service.refresh(rows)["classes"]
    assert candidate["allocations"]["composite"]["endpointMatch"]
    edit([dict(name="standard", classId=candidate["classId"], formFactor="SXM")])
    service.apply(service.review()["revision"])
    catalog = matching_catalog()
    result = service.render(
        catalog,
        recipe=catalog["entries"][0]["identity"][1],
        project="kimi-k3",
        node_type="standard",
        replay_ports=8,
    )
    assert "manifest" not in result
    assert "missing_binding" in {r["code"] for r in result["compatibility"]["reasons"]}


def test_shared_reference_must_match_participating_ports(approved_roce):
    service, data, args, _, _ = approved_roce
    entry = data["entries"][0]
    facts = entry["hardware"]["data"]
    for count in (4, 8):
        facts["network"].update(ports_per_node=count, link_speed_gbps=400)
        entry["compatibility_signature"]["hardware_sha256"] = digest(facts)[7:]
        screen = service.match(data, project=args["project"])["classes"][0]["entries"][0]
        review = service.render(data, **args)
        assert screen["decision"] == review["compatibility"]["decision"]
        if count == 4:
            assert "manifest" not in review and screen["decision"] == "incompatible"
        else:
            assert screen["decision"] == "compatible_with_warnings"
            assert "network_speed_below_reference" in {r["code"] for r in screen["reasons"]}
            assert "manifest" in review


def test_exported_capabilities_match_without_live_state(approved_roce):
    service, data, args, objects, calls = approved_roce
    _zones(service.reader)
    service.reader.nodes[0]["metadata"]["labels"]["reserved"] = ""
    service.reader.outside = [dict(metadata=dict(uid="private-outside", labels={ZONE: "a"}))]
    objects["iha-staged"]["data"]["bindings.yaml"] = "invalid: ["
    snapshot = service.export_capabilities(include_labels=[ZONE, "reserved"])
    text = yaml.safe_dump(snapshot)
    for private in (
        "private-",
        "nad:",
        "kubernetes.io/hostname",
        "providerID",
        "compositePairs",
        "pciAddress",
    ):
        assert private not in text
    assert load_yaml(text.encode()) == snapshot
    options = dict(project=args["project"], required_affinity=_required([_expr(ZONE, "In", "a")]))
    expected = service.match(data, **options)
    service.reader.nodes.clear()
    service.reader.release = "forbidden"
    objects.clear()
    calls.clear()
    result = match_snapshot(data, snapshot, **options)
    assert result["classes"] == expected["classes"]
    assert result["rhoai"] == expected["rhoai"]
    assert result["publicationRevision"] == expected["publicationRevision"]
    multi, single = result["classes"][0]["entries"]
    assert multi["decision"] == "incompatible"
    assert single["reasons"][0]["code"] == "selector_partial_overlap"
    assert not calls
    for rule in (
        _required([_expr("uncaptured", "DoesNotExist")]),
        _required([_expr("uncaptured", "NotIn", "a")]),
    ):
        single = match_snapshot(data, snapshot, required_affinity=rule)["classes"][0]["entries"][1]
        assert single["decision"] == "indeterminate"
        assert single["reasons"][0]["code"] == "selector_unresolved"
    snapshot["classes"][0]["members"].pop()
    with pytest.raises(ValueError, match="revision mismatch"):
        match_snapshot(data, snapshot)


def test_capability_export_requires_verified_membership(approved_roce):
    service, _, _, _, _ = approved_roce
    with pytest.raises(ValueError, match="Hostname"):
        service.export_capabilities(include_labels=["kubernetes.io/hostname"])
    service.reader.deny_labels = True
    with pytest.raises(InventoryError, match="snapshot_membership_changed"):
        service.export_capabilities()
    service.reader.nads[0]["metadata"]["uid"] = "changed"
    assert service.export_capabilities()["classes"] == []


def test_offline_capabilities_cli(approved_roce, monkeypatch, tmp_path, capsys):
    from inference_hardware_adapter import cli, server

    service, data, args, _, _ = approved_roce
    _zones(service.reader)
    monkeypatch.setattr(cli, "Kubernetes", lambda *_: service.reader)
    assert (
        cli.main(
            [
                "shared",
                "export",
                "--kubeconfig",
                "fake",
                "--namespace",
                "test",
                "--include-label",
                ZONE,
            ]
        )
        == 0
    )
    path = tmp_path / "capabilities.yaml"
    path.write_text(capsys.readouterr().out)
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps(data))
    monkeypatch.setattr(cli, "Kubernetes", lambda *_: pytest.fail("unexpected cluster access"))
    flags = [
        "--capabilities",
        str(path),
        "--catalog",
        str(catalog),
        "--project",
        args["project"],
        "--node-selector",
        ZONE + "=b",
    ]
    assert cli.main(["shared", "match", *flags, "--format", "json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["classes"][0]["entries"][1]["placement"]["aggregate"]["eligibleNodes"] == 1
    routes = {}
    monkeypatch.setattr(server, "serve", lambda **kwargs: routes.update(kwargs))
    assert cli.main(["shared", "serve", *flags]) == 0
    assert routes["shared_matches"]() == result and "shared_render" not in routes
    with pytest.raises(SystemExit):
        cli.main(["shared", "render", *flags])


def test_shared_cli_yaml_and_http_results(approved_roce, monkeypatch, tmp_path, capsys):
    from inference_hardware_adapter import cli, server
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from threading import Thread

    service, data, args, _, _ = approved_roce
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(cli, "Kubernetes", lambda *a: service.reader)
    flags = [
        "--kubeconfig",
        "fake",
        "--namespace",
        "test",
        "--catalog",
        str(path),
        "--project",
        args["project"],
        "--recipe",
        args["recipe"],
        "--node-type",
        args["node_type"],
    ]
    assert cli.main(["shared", "render", *flags]) == 1
    blocked = capsys.readouterr()
    assert blocked.out == "" and "missing_reference_network" in blocked.err
    flags += ["--replay-ports", "8"]
    assert cli.main(["shared", "render", *flags]) == 0
    output = capsys.readouterr()
    assert "k8s.v1.cni.cncf.io/networks: |-" in output.out
    assert cli.main(["shared", "render", *flags, "--format", "json"]) == 0
    expected = json.loads(capsys.readouterr().out)
    assert expected["manifest"] == yaml.safe_load(output.out)

    def serve(*, port, shared_matches, shared_render):
        handler = server.handler(shared_matches=shared_matches, shared_render=shared_render)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as srv:
            thread = Thread(target=srv.serve_forever, daemon=True)
            thread.start()

            def get(route):
                conn = HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
                conn.request("GET", "/v1/shared/" + route)
                response = conn.getresponse()
                body = json.loads(response.read())
                conn.close()
                return response.status, body

            try:
                assert get("render") == (200, expected)
                assert get("matches") == (200, service.match(data, project=args["project"]))
                assert get("render?project=other")[0] == 400
                service.reader.nads.clear()
                status, body = get("render")
                assert (status, body) == (409, {"error": "binding_withheld"})
            finally:
                srv.shutdown()
                thread.join()

    monkeypatch.setattr(server, "serve", serve)
    assert cli.main(["shared", "serve", *flags]) == 0


def test_shared_refresh_preserves_unaffected_class(shared_cluster):
    service, rows, objects, edit, _ = shared_cluster
    for i, node in enumerate(service.reader.nodes):
        node["metadata"]["labels"]["node.kubernetes.io/instance-type"] = f"type-{i}"
    classes = service.refresh(rows)["classes"]
    assert len(classes) == 2
    edit(
        [
            dict(name=c["hardware"]["instanceType"], classId=c["classId"], formFactor="SXM")
            for c in classes
        ]
    )
    service.apply(service.review()["revision"])
    service.reader.nodes[0]["metadata"]["uid"] = "replacement"
    result = service.refresh()
    assert result["published"] == ["type-1"] and result["withheld"] == ["type-0"]
    assert result["skipped"]["retired_snapshots"] == 1
    assert service.refresh()["published"] == ["type-1"]


def test_shared_write_conflict_and_limits(shared_cluster, monkeypatch):
    service, rows, objects, edit, calls = shared_cluster
    (c,) = service.refresh(rows)["classes"]
    edit([dict(name="pool-a", classId=c["classId"], formFactor="SXM")])
    service.apply(service.review()["revision"])
    rows[0]["padding"] = "x" * 1048576
    before = deepcopy(objects)
    with pytest.raises(InventoryError, match="too_large"):
        service.refresh(rows)
    assert objects == before
    original = service.maps.replace

    def conflict(obj):
        if obj["metadata"]["name"] == "iha-inventory":
            objects["iha-inventory"]["metadata"]["resourceVersion"] = "300"
        return original(obj)

    monkeypatch.setattr(service.maps, "replace", conflict)
    service.reader.nodes[0]["spec"] = {"unschedulable": True}
    with pytest.raises(InventoryError, match="configmap_conflict"):
        service.refresh()
    assert service.catalog()["nodeTypes"] == []
    assert objects["iha-inventory"]["metadata"]["resourceVersion"] == "300"


def test_hardware_decision_drift_and_revocation(class_inputs, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    reader, rows, _, _ = class_inputs
    store = ApprovalStore(tmp_path / "cluster")

    def current():
        return review_classes(reader, store, rows)["classes"][0]

    c = current()
    assert c["localApproval"] == {"state": "unreviewed"} and not c["approvalBlockers"]
    kwargs = dict(class_id=c["classId"], revision=c["revision"], form_factor="SXM")
    decision = approve_class(reader, store, rows, **kwargs)
    assert decision["state"] == "approved" and current()["localApproval"] == decision
    assert approve_class(reader, store, rows, **kwargs) == decision
    assert (
        review_classes(reader, ApprovalStore(tmp_path / "other"), rows)["classes"][0][
            "localApproval"
        ]["state"]
        == "unreviewed"
    )
    with pytest.raises(InventoryError, match="revoke_before"):
        approve_class(reader, store, rows, **{**kwargs, "form_factor": "PCIE"})
    rows[0]["stack"] = {"kernel": "changed"}
    assert current()["localApproval"]["state"] == "stale"
    with pytest.raises(InventoryError, match="revision_changed"):
        approve_class(reader, store, rows, **kwargs)
    newer = approve_class(reader, store, rows, **{**kwargs, "revision": current()["revision"]})
    with pytest.raises(InventoryError, match="class_decision_changed"):
        revoke_class(store, class_id=c["classId"], decision_id=decision["decisionId"])
    revoked = revoke_class(store, class_id=c["classId"], decision_id=newer["decisionId"])
    assert revoked["state"] == "revoked" and current()["localApproval"] == revoked
    path = store._class_path(c["classId"])
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text(json.dumps({**store.read_class(c["classId"]), "state": "approved"}))
    with pytest.raises(InventoryError, match="invalid_class_approval"):
        current()


def test_class_approval_fails_closed(class_inputs, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    reader, rows, _, _ = class_inputs
    store = ApprovalStore(tmp_path / "cluster")
    for evidence in ([], rows[:1]):
        for c in review_classes(reader, store, evidence)["classes"]:
            assert c["approvalBlockers"]
            with pytest.raises(InventoryError, match="class_has_blockers"):
                approve_class(
                    reader,
                    store,
                    evidence,
                    class_id=c["classId"],
                    revision=c["revision"],
                    form_factor="SXM",
                )
    assert not store.directory.exists()


def matching_catalog():
    profile = load_yaml((ROOT / "site.yaml").read_bytes())
    data = catalog(profile, {"inter_node_transport": "roce", "rdma": True})
    multi = data["entries"][0]
    multi["id"] = "multi"
    glm = next((ROOT.parents[1] / "glm-5.3-flash").rglob("llminferenceservice.yaml")).read_bytes()
    single = deepcopy(multi)
    single.update(
        id="single",
        identity=["glm", "single", "rhoai", "3.6"],
        scope="single-node",
        artifacts=[{"body": glm.decode(), "sha256": digest(glm)[7:]}],
    )
    single["hardware"]["data"]["network"] = {"required": False}
    single["compatibility_signature"]["hardware_sha256"] = digest(single["hardware"]["data"])[7:]
    data["entries"].append(single)
    return data


def test_catalog_decisions_keep_entries_isolated(class_inputs, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    reader, rows, _, _ = class_inputs
    store = ApprovalStore(tmp_path / "cluster")
    data = matching_catalog()

    def extra(name, index=1):
        e = deepcopy(data["entries"][index])
        e["id"] = e["identity"][1] = name
        data["entries"].append(e)
        return e

    extra("older")["identity"][3] = "3.5"
    extra("blocked")["blocked"] = True
    extra("tampered")["artifacts"][0]["body"] += "\n"
    extra("changed")["hardware"]["data"]["accelerators"]["model"] = "B200"
    mismatch = extra("mismatch")
    mismatch["hardware"]["data"]["accelerators"]["model"] = "B200"
    mismatch["hardware"]["data"]["host"] = {"cpu_architecture": "aarch64"}
    mismatch["compatibility_signature"]["hardware_sha256"] = digest(mismatch["hardware"]["data"])[
        7:
    ]
    slow = extra("slow", 0)
    slow["hardware"]["data"]["network"].update(ports_per_node=8, link_speed_gbps=400)
    slow["compatibility_signature"]["hardware_sha256"] = digest(slow["hardware"]["data"])[7:]
    (c,) = discover_classes(reader, rows)["classes"]
    approve_class(
        reader, store, rows, class_id=c["classId"], revision=c["revision"], form_factor="SXM"
    )
    reader.calls.clear()
    report = match_catalog(data, reader, store, rows)
    assert (
        sum(path.startswith("/api/v1/nodes?") for path in reader.calls) == 2
    )  # two pages, one read
    assert "private-" not in json.dumps(report) and "manifest" not in json.dumps(report)
    (group,) = report["classes"]
    results = {r["entryId"]: r for r in group["entries"]}
    assert sum(group["counts"].values()) == report["entryCount"] == 8
    assert results["single"]["decision"] == "compatible"
    assert results["multi"]["decision"] == "indeterminate"
    assert {r["code"] for r in results["multi"]["reasons"]} == {
        "missing_reference_network",
        "missing_binding",
    }
    assert results["blocked"]["decision"] == "unsupported"
    assert results["older"]["decision"] == "compatible_with_warnings"
    assert results["older"]["hardwareDecision"] == "compatible"
    assert results["older"]["platformStatus"] == "older"
    assert group["suggestedEntryIds"] == ["single", "older"]
    (warning,) = results["older"]["reasons"]
    assert warning["code"] == "older_rhoai_recipe" and warning["severity"] == "warning"
    assert "3.5" in warning["message"] and "3.6.0" in warning["message"]
    assert results["tampered"]["decision"] == results["changed"]["decision"] == "indeterminate"
    assert results["mismatch"]["decision"] == "incompatible"
    assert {r["code"] for r in results["mismatch"]["reasons"]} == {
        "architecture",
        "accelerator_variant",
    }
    assert {r["code"] for r in results["slow"]["reasons"]} == {
        "network_speed_below_reference",
        "missing_binding",
    }
    data["entries"].append(deepcopy(data["entries"][0]))
    with pytest.raises(ValueError, match="unique"):
        match_catalog(data, reader, store, rows)


@pytest.mark.parametrize(
    "release,status,decision",
    [
        ("3.6.9", "exact", "compatible"),
        ("3.10.1", "older", "compatible_with_warnings"),
        ("3.5.2", "unverified", "indeterminate"),
        ("4.0.0", "unverified", "indeterminate"),
        ("forbidden", "unknown", "indeterminate"),
        (None, "unknown", "indeterminate"),
    ],
)
def test_platform_screen_is_dynamic_and_independent(
    class_inputs, tmp_path, monkeypatch, release, status, decision
):
    reader, rows, _, _ = class_inputs
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    store = ApprovalStore(tmp_path / "cluster")
    (c,) = discover_classes(reader, rows)["classes"]
    approve_class(
        reader, store, rows, class_id=c["classId"], revision=c["revision"], form_factor="SXM"
    )
    reader.release = release
    catalog = matching_catalog()
    standalone = deepcopy(catalog["entries"][1])
    standalone.update(id="standalone", identity=["glm", "single", "vllm", "v0.24.0"])
    catalog["entries"].append(standalone)
    report = match_catalog(catalog, reader, store, rows)
    (group,) = report["classes"]
    multi, single, other = group["entries"]
    assert single["platformStatus"] == status and single["decision"] == decision
    assert single["hardwareDecision"] == other["hardwareDecision"] == "compatible"
    assert other["platformStatus"] == "independent" and other["decision"] == "unsupported"
    assert group["suggestedEntryIds"] == (["single"] if status in ("exact", "older") else [])
    assert multi["decision"] == "indeterminate"
    if status == "older":
        assert "older_rhoai_recipe" in {r["code"] for r in multi["reasons"]}
    if release == "forbidden":
        assert report["rhoai"] == {"state": "unknown", "reason": "forbidden"}
    if not release:
        assert report["rhoai"]["state"] == "absent"


def test_class_api_matches_cli_and_refreshes_without_fallback(
    class_inputs, tmp_path, monkeypatch, capsys
):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from inference_hardware_adapter import cli, server

    reader, rows, _, _ = class_inputs
    monkeypatch.setattr(cli, "Kubernetes", lambda *args: reader)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    args = ["--kubeconfig", "operator-only"]
    for i, row in enumerate(rows):
        path = tmp_path / f"private-{i}.json"
        path.write_text(json.dumps(row))
        args.extend(["--snapshot", str(path)])
    cli.main(["classes", "discover", *args, "--format", "json"])
    expected = json.loads(capsys.readouterr().out)
    assert expected == review_classes(reader, ApprovalStore(Path("operator-only")), rows)

    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(matching_catalog()))
    catalog_args = ["--catalog", str(path)]

    def serve(*, port, classes, matches):
        assert port == 8766
        with ThreadingHTTPServer(
            ("127.0.0.1", 0), server.handler(classes=classes, matches=matches)
        ) as srv:
            thread = Thread(target=srv.serve_forever, daemon=True)
            thread.start()

            def request(path="/v1/classes", **headers):
                conn = HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
                conn.request("GET", path, headers=headers)
                response = conn.getresponse()
                assert response.getheader("Cache-Control") == "no-store"
                data = json.loads(response.read())
                conn.close()
                return response.status, data

            try:
                assert request("/v1/preview")[0] == 404
                assert request("/v1/classes?kubeconfig=other")[0] == 400
                assert request(Origin="https://untrusted.example")[0] == 403
                assert request() == (200, expected)
                endpoint = "/v1/classes/matches"
                assert request(endpoint + "?catalog=other")[0] == 400
                assert "entries" not in request(endpoint)[1]["classes"][0]
                c = expected["classes"][0]
                cli.main(
                    [
                        "classes",
                        "approve",
                        *args,
                        "--class-id",
                        c["classId"],
                        "--revision",
                        c["revision"],
                        "--form-factor",
                        "SXM",
                        "--format",
                        "json",
                    ]
                )
                decision = json.loads(capsys.readouterr().out)
                assert request()[1]["classes"][0]["localApproval"] == decision
                cli.main(["classes", "match", *args, *catalog_args, "--format", "json"])
                matched = json.loads(capsys.readouterr().out)
                assert matched["classes"][0]["counts"]["compatible"] == 1
                assert request(endpoint) == (200, matched)
                reader.nodes[0]["spec"] = {"unschedulable": True}
                stale = request(endpoint)[1]["classes"][0]
                assert stale["approvalState"] == "stale" and "entries" not in stale
                reader.nodes[0].pop("spec")
                cli.main(
                    [
                        "classes",
                        "revoke",
                        "--kubeconfig",
                        "operator-only",
                        "--class-id",
                        c["classId"],
                        "--decision-id",
                        decision["decisionId"],
                    ]
                )
                assert request()[1]["classes"][0]["localApproval"]["state"] == "revoked"
                assert "entries" not in request(endpoint)[1]["classes"][0]
                reader.nodes[0]["spec"] = {"unschedulable": True}
                assert request()[1]["classes"][0]["readyNodes"] == 1
                reader.version = "changed"
                assert request() == (503, {"error": "inventory_unavailable"})
                assert request(endpoint) == (503, {"error": "inventory_unavailable"})
            finally:
                srv.shutdown()
                thread.join()

    monkeypatch.setattr(server, "serve", serve)
    assert cli.main(["classes", "serve", *args, *catalog_args]) == 0


def test_runtime_refresh_withholds_prior_result_on_drift_or_denial(pool, tmp_path):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from inference_hardware_adapter.server import handler

    reader, p = pool
    revision = inspect(reader, p)["revision"]

    def evaluate():
        return adapt(SOURCE, p, reader=reader, approved=[revision])

    (tmp_path / "fixture.json").write_text("never serve stale fallback")
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(evaluate, tmp_path)) as srv:
        thread = Thread(target=srv.serve_forever, daemon=True)
        thread.start()

        def request(path="/v1/preview", headers=None, method="GET"):
            c = HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
            c.request(method, path, headers=headers or {})
            response = c.getresponse()
            data = response.read()
            c.close()
            return response.status, data

        try:
            assert request(headers={"Origin": "https://untrusted.example"})[0] == 403
            assert request(method="POST")[0] == 501
            status, body = request("/fixture.json")
            assert status == 200 and "manifest" in json.loads(body)
            reader.nads.pop()
            status, body = request()
            assert status == 200 and "manifest" not in json.loads(body)
            assert b"missing_binding" in body and b"unapproved_revision" in body
            reader.version = "42"
            assert request("/fixture.json")[0] == 503
        finally:
            srv.shutdown()
            thread.join()
