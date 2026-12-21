import hashlib
import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
import rfc8785
import yaml

from inference_hardware_adapter import adapt, load_yaml

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
KIMI = FIXTURES / "kimi-k3/rhoai-3.6"
GLM = FIXTURES / "glm-5.3-flash/rhoai-3.6"
SOURCE = (KIMI / "reference.yaml").read_bytes()
SINGLE = next(GLM.rglob("llminferenceservice.yaml"))


def profile(folder=KIMI):
    return load_yaml((folder / "site.yaml").read_bytes())


def blocked(result, decision, code):
    assert result["compatibility"]["decision"] == decision
    assert code in {r["code"] for r in result["compatibility"]["reasons"]}
    assert {"manifest", "manifestDigest", "diff"}.isdisjoint(result)


def test_janus_reproduces_observed_artifact_and_replayable_diff():
    original = load_yaml(SOURCE)
    expected = load_yaml((KIMI / "janus-shared-rdma.yaml").read_bytes())
    result = adapt(SOURCE, profile())
    assert result["manifest"] == expected
    assert (
        result["manifestDigest"] == "sha256:" + hashlib.sha256(rfc8785.dumps(expected)).hexdigest()
    )
    assert result["compatibility"]["decision"] == "compatible_with_warnings"
    assert result["compatibility"]["reasons"][0]["code"] == "network_speed_unknown"
    for change in result["diff"]:
        parent = original
        *path, key = [
            k.replace("~1", "/").replace("~0", "~") for k in change["path"].split("/")[1:]
        ]
        for step in path:
            parent = parent[int(step) if isinstance(parent, list) else step]
        if change["op"] == "add":
            assert key not in parent
        else:
            assert parent.pop(key) == change["before"]
        if change["op"] != "remove":
            parent[key] = change["after"]
    assert original == expected


def test_glm_ignores_spare_nodes_and_does_not_add_rdma():
    source = SINGLE.read_bytes()
    p = profile(GLM)
    result = adapt(source, p)
    assert result["compatibility"]["decision"] == "compatible"
    rendered = deepcopy(result["manifest"])
    assert rendered["metadata"].pop("namespace") == "chat"
    assert rendered["spec"]["template"].pop("nodeSelector") == p["site"]["nodeSelector"]
    assert rendered == load_yaml(source)
    p["site"]["nodes"] = 1
    assert adapt(source, p)["manifest"] == result["manifest"]


def test_do_not_treat_split_domains_as_tp8_or_implicitly_rewrite_tp():
    p = profile(GLM)
    p["site"]["domainSizes"] = [4, 4]
    blocked(adapt(SINGLE.read_bytes(), p), "unsupported", "untested_nvlink_domains")
    del p["site"]["domainSizes"]
    blocked(adapt(SINGLE.read_bytes(), p), "indeterminate", "missing_evidence")
    p["site"].update(gpusPerNode=4, nodes=2, domainSizes=[4])
    blocked(adapt(SINGLE.read_bytes(), p), "incompatible", "gpus_per_node")


def test_port_count_cannot_be_traded_for_bandwidth():
    p = profile()
    p["source"]["network"] = {"transport": "roce", "portsPerNode": 8, "referenceMbps": 200000}
    ports = p["site"]["network"]["ports"]
    for port in ports:
        port["speedMbps"] = 400000
    del ports[4:]
    blocked(adapt(SOURCE, p), "incompatible", "port_layout")


def test_per_port_speed_warning_and_legacy_missing_reference():
    p = profile()
    reason = adapt(SOURCE, p)["compatibility"]["reasons"][0]
    assert reason["field"] == "source.network.referenceMbps"
    assert "8 × 200 Gbps" in reason["message"]
    p["source"]["network"]["manualReplay"] = False
    blocked(adapt(SOURCE, p), "indeterminate", "missing_evidence")
    p["source"]["network"]["referenceMbps"] = 200000
    assert adapt(SOURCE, p)["compatibility"]["decision"] == "compatible"
    p["site"]["network"]["ports"][4]["speedMbps"] = 100000
    report = adapt(SOURCE, p)["compatibility"]
    assert report["decision"] == "compatible_with_warnings"
    assert report["reasons"][0]["code"] == "network_speed_below_reference"
    del p["site"]["network"]["ports"][0]["speedMbps"]
    reasons = adapt(SOURCE, p)["compatibility"]["reasons"]
    assert {(r["code"], r["field"]) for r in reasons} == {
        ("network_speed_below_reference", "network.speed"),
        ("network_speed_unknown", "site.network.ports.speedMbps"),
    }


def test_resource_count_alone_does_not_establish_a_binding():
    p = profile()
    p["site"]["network"]["unitsPerPod"] = 8
    del p["site"]["network"]["ports"][2]["nad"]
    blocked(adapt(SOURCE, p), "indeterminate", "missing_binding")
    del p["site"]["network"]
    blocked(adapt(SOURCE, p), "indeterminate", "missing_binding")


def test_advertised_only_never_fabricates_observation_or_reference():
    p = profile()
    for port in p["site"]["network"]["ports"]:
        del port["speedMbps"]
        port["advertisedMbps"] = 400000
    reasons = adapt(SOURCE, p)["compatibility"]["reasons"]
    assert {r["field"] for r in reasons} == {
        "source.network.referenceMbps",
        "site.network.ports.speedMbps",
    }
    assert all(r["code"] == "network_speed_unknown" for r in reasons)
    assert "400" not in json.dumps(reasons)


def test_conflicting_observed_aliases_rejected():
    p = profile()
    p["site"]["network"]["ports"][0]["observedMbps"] = 400000
    with pytest.raises(ValueError):
        adapt(SOURCE, p)


def test_distinct_sriov_pools_not_aggregate_count():
    p = profile()
    n = p["site"]["network"]
    n["mode"] = "sriov"
    for key in ("unitsPerPod", "allocatableUnits", "resource", "exclusivePorts"):
        del n[key]
    for i, port in enumerate(n["ports"]):
        port.update(vfResource=f"example.org/p{i}", nad=f"vf-{i}")
    result = adapt(SOURCE, p)
    for role in ("worker", "template"):
        r = result["manifest"]["spec"][role]["containers"][0]["resources"]
        for values in r.values():
            assert [values[f"example.org/p{i}"] for i in range(8)] == ["1"] * 8
            assert "nvidia.com/roce" not in values
    n["ports"][1]["vfResource"] = n["ports"][0]["vfResource"]
    blocked(adapt(SOURCE, p), "unsupported", "unsupported_binding")


@pytest.mark.parametrize("attested", [None, False])
def test_whole_node_gpu_placement_does_not_require_a_port_reservation(attested):
    p = profile()
    net = p["site"]["network"]
    if attested is None:
        del net["exclusivePorts"]
    else:
        net["exclusivePorts"] = attested
    result = adapt(SOURCE, p)
    assert result["manifest"] == load_yaml((KIMI / "janus-shared-rdma.yaml").read_bytes())
    assert result["compatibility"]["decision"] == "compatible_with_warnings"
    assert any(
        r["code"] == "external_nic_coordination" and r["severity"] == "warning"
        for r in result["compatibility"]["reasons"]
    )
    p["site"].update(gpusPerNode=16, domainSizes=[16])
    blocked(adapt(SOURCE, p), "incompatible", "gpus_per_node")
    p["site"].update(gpusPerNode=8, domainSizes=[8], dedicated=False)
    blocked(adapt(SOURCE, p), "incompatible", "sharing_mode")


def test_priority_and_all_reasons():
    p = profile()
    p["site"].update(
        dedicated=False,
        domainSizes=[4, 4],
        allocatableMilliCPU=31999,
        allocatableBytes=512 * 1024**3 - 1,
        nodes=1,
    )
    p["site"]["network"].update(exclusivePorts=False, allToAll=False)
    del p["site"]["network"]["ports"][0]["nad"]
    result = adapt(SOURCE, p)
    blocked(result, "unsupported", "untested_nvlink_domains")
    reasons = result["compatibility"]["reasons"]
    assert {
        "insufficient_cpu",
        "insufficient_memory",
        "insufficient_nodes",
        "sharing_mode",
        "port_exclusivity",
        "fabric_connectivity",
        "missing_binding",
        "network_speed_unknown",
    } <= {r["code"] for r in reasons}
    assert {r["role"] for r in reasons if r["code"] == "insufficient_cpu"} == {"leader", "worker"}
    assert adapt(SOURCE, dict(reversed(list(p.items())))) == result


def test_changed_source_is_not_rendered():
    blocked(adapt(SOURCE + b"\n", profile()), "indeterminate", "stale_revision")


def test_selector_without_live_membership_requires_evidence():
    p = profile()
    assert "manifest" in adapt(SOURCE, p, node_selector=p["site"]["nodeSelector"])
    blocked(adapt(SOURCE, p, node_selector={"rack": "a"}), "indeterminate", "selector_unresolved")
    for invalid in ({"bad key": "x"}, {"foo": True}, {"key": "a,b"}):
        with pytest.raises(ValueError):
            adapt(SOURCE, p, node_selector=invalid)


def test_shared_units_are_explicit_and_bounded():
    p = profile()
    n = p["site"]["network"]
    n["unitsPerPod"] = 2
    manifest = adapt(SOURCE, p)["manifest"]
    for role in ("worker", "template"):
        res = manifest["spec"][role]["containers"][0]["resources"]
        assert res["limits"]["nvidia.com/roce"] == res["requests"]["nvidia.com/roce"] == "2"
    n["unitsPerPod"] = 9
    blocked(adapt(SOURCE, p), "incompatible", "insufficient_network_units")
    del n["allocatableUnits"]
    blocked(adapt(SOURCE, p), "indeterminate", "missing_evidence")


def test_ambiguous_selector_and_unknown_site_fields_refused():
    for update in (
        {"nodeSelector": {}},
        {"nodeSelector": {"node-type": True}},
        {"gpuResource": "cpu"},
        {"overrideArgs": ["--port", "8001"]},
    ):
        p = profile()
        p["site"].update(update)
        with pytest.raises(ValueError):
            adapt(SOURCE, p)


def test_preserve_unknown_workload_instead_of_guessing():
    original = load_yaml(SOURCE)
    original["spec"]["parallelism"]["expert"] = 8
    data = yaml.safe_dump(original).encode()
    p = profile()
    p["source"]["artifactDigest"] = "sha256:" + hashlib.sha256(data).hexdigest()
    blocked(adapt(data, p), "unsupported", "unsupported_layout")


def test_cli_output(tmp_path):
    args = [
        "adapter",
        "render",
        str(KIMI / "reference.yaml"),
        "--profile",
        str(KIMI / "site.yaml"),
        "--format",
        "yaml",
    ]
    proc = subprocess.run(args, capture_output=True, check=True)
    assert load_yaml(proc.stdout) == load_yaml((KIMI / "janus-shared-rdma.yaml").read_bytes())
    assert json.loads(proc.stderr)["decision"] == "compatible_with_warnings"
    args[2] = str(SINGLE)
    proc = subprocess.run(args, capture_output=True)
    assert proc.returncode == 1 and not proc.stdout
    assert json.loads(proc.stderr)["decision"] == "indeterminate"
    invalid = tmp_path / "profile.yaml"
    invalid.write_bytes((KIMI / "site.yaml").read_bytes() + b"kind: duplicate\n")
    args[4] = str(invalid)
    proc = subprocess.run(args, capture_output=True)
    assert proc.returncode == 2 and not proc.stdout and b"Traceback" not in proc.stderr


@pytest.mark.parametrize("bad", [b"a: 1\na: 2", b"a: 1\n---\nb: 1", b"a: &a x\nb: *a"])
def test_reject_ambiguous_yaml(bad):
    with pytest.raises(ValueError):
        load_yaml(bad)
