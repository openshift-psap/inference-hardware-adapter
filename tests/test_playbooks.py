from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from inference_hardware_adapter.playbooks import build_reviews

ROOT = Path(__file__).resolve().parents[1] / "fixtures/glm-5.3-flash/rhoai-3.6"


@pytest.fixture
def inputs():
    binding = yaml.safe_load((ROOT / "site.yaml").read_text())
    recipe = yaml.safe_load(next(ROOT.rglob("recipe.yaml")).read_text())
    hardware = yaml.safe_load((ROOT / recipe["hardware_profile"]).read_text())
    manifest = next(ROOT.rglob("llminferenceservice.yaml")).read_text()
    identity = [recipe["model_id"], recipe["recipe_id"], "rhoai", "3.6"]
    entry = {
        "id": json.dumps(identity, separators=(",", ":")),
        "identity": identity,
        "scope": recipe["deployment"]["scope"],
        "blocked": False,
        "artifacts": [{"body": manifest, "sha256": hashlib.sha256(manifest.encode()).hexdigest()}],
        "hardware": {"data": hardware},
        "compatibility_signature": {"hardware_sha256": binding["source"]["hardwareDigest"][7:]},
    }
    return {"entries": [entry]}, binding


def test_preview_uses_class_specific_results_without_exposing_inventory(inputs):
    catalog, binding = inputs
    split = deepcopy(binding)
    split["site"].update(nodeType="split", domainSizes=[4, 4])
    result = build_reviews(catalog, [binding, split])
    assert build_reviews(catalog, [split, binding]) == result
    assert "allocatableBytes" not in json.dumps(result)
    entry = result["entries"][catalog["entries"][0]["id"]]
    assert entry["reviews"]["local-h200"]["manifest"]["spec"]["parallelism"] == {"tensor": 8}
    refusal = entry["reviews"]["split"]
    assert refusal["compatibility"]["decision"] == "unsupported"
    assert "manifest" not in refusal
    assert refusal["inputs"]["catalog"] == entry["catalog"]["metadata"]["revision"]


@pytest.mark.parametrize("change", ["artifact", "hardware", "blocked", "identity", "duplicate"])
def test_preview_rejects_stale_or_ambiguous_catalog(inputs, change):
    catalog, binding = inputs
    entry = catalog["entries"][0]
    if change == "artifact":
        entry["artifacts"][0]["body"] += "\n"
    elif change == "hardware":
        entry["hardware"]["data"]["profile_revision"] += 1
    elif change == "blocked":
        entry["blocked"] = True
    elif change == "identity":
        entry["identity"][-1] = "3.5"
    else:
        catalog["entries"].append(entry)
    with pytest.raises(ValueError):
        build_reviews(catalog, [binding])
