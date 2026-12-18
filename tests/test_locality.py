import json

import pytest
import yaml

from inference_hardware_adapter.cli import main
from inference_hardware_adapter.locality import node_locality


@pytest.fixture
def row():
    def endpoint(bdf, numa):
        return dict(
            bdf=bdf,
            numa=numa,
            ancestry=["pci0000:00", "0000:00:01.0", bdf],
            acs={"0000:00:01.0": "clear"},
        )

    return dict(
        apiVersion="inventory.rhaii.io/v1alpha1",
        kind="NodeHardwareSnapshot",
        nodeUID="private-node",
        scope="physical-host",
        observedAt="2026-12-18T00:00:00Z",
        numa=[
            dict(id=0, cpuList="0-3", distances=[10, 21]),
            dict(id=1, cpuList="4-7", distances=[22, 10]),
        ],
        gpus=[dict(endpoint("0000:02:00.0", 1), uuid="GPU-private")],
        ports=[
            dict(endpoint("0000:03:00.0", 0), number=i, state=state)
            for i, state in [(1, "ACTIVE"), (2, "DOWN")]
        ],
    )


def test_all_ports_and_directional_distance(row):
    result = node_locality(row)
    first, second = result["paths"]
    assert first == dict(second, port=0)
    assert first["commonBridge"] == "bridge-0"
    assert first["gpuLinks"] == first["portLinks"] == 1
    assert first["locality"] == "remote" and first["distance"] == 22
    assert result["ports"][1]["state"] == "DOWN"
    assert first["visibleAcs"] == "clear"
    row["ports"][0]["acs"]["0000:00:01.0"] = "redirect"
    assert node_locality(row)["counts"]["acsRedirect"] == 1


def test_missing_or_flat_paths_do_not_fabricate_links(row):
    row["ports"][0].update(numa=-1, ancestry=["pci0000:00", "0000:00:02.0"])
    row["ports"][1].update(bdf="0000:00:03.0", ancestry=["pci0000:00", "0000:00:03.0"])
    row["numa"][1]["distances"] = [10]
    first, second = node_locality(row)["paths"]
    assert first["sharedRoot"] is None and first["locality"] == "unknown"
    assert second["sharedRoot"] is True
    for edge in first, second:
        assert edge["visibleAcs"] == "unknown"
        assert not {"distance", "gpuLinks", "portLinks", "commonBridge"}.intersection(edge)


def test_guest_and_cross_root_are_not_physical_pairings(row):
    row["scope"] = "guest"
    row["ports"][1].update(ancestry=["pci0000:03", "0000:03:00.0"], numa=1)
    info = node_locality(row)
    assert info["scope"] == "guest" and info["counts"]["differentRoot"] == 1
    path = info["paths"][1]
    assert path["locality"] == "same-numa" and not path["sharedRoot"]
    assert "commonBridge" not in path


def test_cli_private_replay(row, tmp_path, capsys):
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(row))
    args = ["locality", "--snapshot", str(path)]
    main(args)
    text = capsys.readouterr().out
    assert "private" not in text and "0000:" not in text
    full = yaml.safe_load(text)["nodes"][0]
    assert full["numa"][0]["cpuList"] == "0-3"
    main([*args, "--summary", "--format", "json"])
    summary = json.loads(capsys.readouterr().out)["nodes"][0]
    assert summary["counts"] == full["counts"] and "paths" not in summary
    with pytest.raises(SystemExit):
        main([*args, "--snapshot", str(path)])
    assert "Duplicate Node UID" in capsys.readouterr().err
