import json
from types import SimpleNamespace

import pytest

from inference_hardware_adapter import collector
from inference_hardware_adapter.inventory import InventoryError


@pytest.mark.parametrize(
    "fault", [None, "wrong_node", "bad_log", "replaced", "failed", "cleanup", "wrong_revision"]
)
def test_pinned_collection_and_cleanup(tmp_path, monkeypatch, fault):
    config = collector.Collection(
        image="fork",
        scope="guest",
        namespace="hardware",
        output=tmp_path / "private",
    )
    node = {"metadata": {"name": "worker", "uid": "node-1"}}
    calls = []

    def command(client, namespace, action, *args, data):
        assert namespace == "hardware"
        body = json.loads(data)
        calls.append(action)
        if action == "create":
            spec = body["spec"]
            assert spec["containers"][0]["image"] == collector.FORK_IMAGE
            assert "@sha256:" in collector.FORK_IMAGE
            assert spec["automountServiceAccountToken"] is False
            assert spec["securityContext"]["runAsNonRoot"]
            assert not spec.get("hostNetwork") and not spec.get("volumes")
            assert set(spec["containers"][0]["resources"]["requests"]) == {"cpu", "memory"}
            body["metadata"]["uid"] = "original"
            return json.dumps(body)
        assert action == "delete" and "--raw" in args
        assert body["preconditions"] == {"uid": "original"}
        if fault == "cleanup":
            raise InventoryError("denied")

    def get(path):
        if path == "/api/v1/nodes/worker":
            return node
        if "/log?" in path:
            return {
                "scope": "guest",
                "nodeUID": "bad" if fault == "bad_log" else "node-1",
                "collectorVersion": "other"
                if fault == "wrong_revision"
                else collector.FORK_REVISION,
            }
        return {
            "metadata": {"uid": "new" if fault == "replaced" else "original"},
            "spec": {"nodeName": "other" if fault == "wrong_node" else "worker"},
            "status": {"phase": "Failed" if fault == "failed" else "Succeeded"},
        }

    monkeypatch.setattr(collector, "command", command)
    client = SimpleNamespace(get=get)
    dest = config.output / "node-0.json"
    if fault:
        with pytest.raises(
            InventoryError,
            match="collector_revision_mismatch" if fault == "wrong_revision" else None,
        ):
            collector.collect(client, config, [node])
        assert not dest.exists()
    else:
        rows = collector.collect(client, config, [node])
        assert rows[0]["collectorImage"] == config.image
        assert json.loads(dest.read_bytes()) == rows[0]
        assert dest.stat().st_mode & 0o777 == 0o600
        with pytest.raises(FileExistsError):
            collector.collect(client, config, [node])
    assert calls == ["create", "delete"]


def test_mutable_image_rejected_before_create(tmp_path):
    config = collector.Collection(
        image="registry.example/image:latest",
        scope="guest",
        namespace="hardware",
        output=tmp_path / "private",
    )
    with pytest.raises(InventoryError, match="digest"):
        config.pod({"name": "node", "uid": "uid"})


def test_gpu_toleration_is_opt_in_and_exact(tmp_path):
    config = collector.Collection(
        image="registry.example/test@sha256:" + "b" * 64,
        scope="guest",
        namespace="hardware",
        output=tmp_path,
    )
    node = {"name": "worker", "uid": "one"}
    assert "tolerations" not in config.pod(node)["spec"]
    config.gpu_taint = "timed-hold"
    assert config.pod(node)["spec"]["tolerations"] == [
        dict(key="nvidia.com/gpu", operator="Equal", effect="NoSchedule", value="timed-hold")
    ]
