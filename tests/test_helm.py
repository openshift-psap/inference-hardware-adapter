"""Exercise rendered Helm hooks offline, without a kubeconfig or Kubernetes API."""

import os
from pathlib import Path
import shutil
import subprocess
import tomllib

import pytest
import yaml

from inference_hardware_adapter.documents import load_yaml
from inference_hardware_adapter.shared import Catalog, Inventory, Stage

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "deploy"
IMAGE = "registry.example/adapter@sha256:" + "b" * 64
pytestmark = pytest.mark.skipif(not shutil.which("helm"), reason="Helm required for chart checks")


def render(*args, values=None, chart=CHART):
    text = subprocess.check_output(
        ["helm", "template", "iha", str(chart), "--namespace", "inventory", "-f", "-", *args],
        input=yaml.safe_dump(values or {}),
        text=True,
        stderr=subprocess.PIPE,
    )
    return list(yaml.safe_load_all(text))


def test_package_preserves_live_configmaps_on_reinstall_and_upgrade(tmp_path):
    metadata = yaml.safe_load((CHART / "Chart.yaml").read_text())
    assert (
        metadata["appVersion"]
        == tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    )
    subprocess.run(["helm", "package", str(CHART), "-d", str(tmp_path)], check=True)
    package = tmp_path / f"{metadata['name']}-{metadata['version']}.tgz"
    install = render(chart=package)
    assert all(d["kind"] != "ConfigMap" for d in install)
    (job,) = [d for d in install if d["kind"] == "Job"]
    assert job["metadata"]["annotations"]["helm.sh/hook"] == "post-install"
    seed = job["spec"]["template"]["spec"]["containers"][0]
    # Execute the actual rendered script with a local create-only API stand-in.
    oc = tmp_path / "oc"
    oc.write_text("""#!/bin/sh
set -eu
test "$1" = -n && test "$2" = inventory || exit 4
case "$3" in
  get) if test -e "$5"; then echo "$5"; fi ;;
  create) cat > pending; name=$(awk '/^  name: / { print $2; exit }' pending)
          test ! -e "$name"; mv pending "$name" ;;
  *) exit 3 ;;
esac
""")
    oc.chmod(0o700)

    def bootstrap():
        subprocess.run(
            seed["command"] + seed["args"],
            cwd=tmp_path,
            check=True,
            env={"PATH": str(tmp_path) + os.pathsep + "/usr/bin:/bin"},
        )

    bootstrap()
    for name, model in (
        ("iha-inventory", Inventory),
        ("iha-staged", Stage),
        ("iha-catalog", Catalog),
    ):
        path = tmp_path / name
        (value,) = yaml.safe_load(path.read_text())["data"].values()
        model.model_validate(load_yaml(value.encode()))
        path.write_text("operator state: " + name)
    bootstrap()
    for name in ("iha-inventory", "iha-staged", "iha-catalog"):
        assert (tmp_path / name).read_text() == "operator state: " + name
    upgrade = render("--is-upgrade", chart=package)
    assert upgrade == render(chart=package, values={"bootstrap": {"enabled": False}})
    assert [d["kind"] for d in upgrade] == ["Role"] * 3


def test_refresh_is_suspended_and_has_no_draft_or_collection_access():
    values = {
        "refresh": {"enabled": True, "image": IMAGE, "nadProjects": ["chat"]},
        "subjects": {
            "consumers": [{"kind": "ServiceAccount", "name": "configiq", "namespace": "dashboard"}]
        },
    }
    objects = render("--is-upgrade", values=values)
    (job,) = [d for d in objects if d["kind"] == "CronJob"]
    assert job["spec"]["suspend"] is True
    pod = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    (container,) = pod["containers"]
    assert container["image"] == IMAGE
    assert container["args"] == [
        "shared",
        "refresh",
        "--namespace",
        "inventory",
        "--kubeconfig",
        "/etc/iha/kubeconfig",
    ]
    assert pod["serviceAccountName"] == "iha-refresh"
    assert container["securityContext"]["readOnlyRootFilesystem"]
    (role,) = [d for d in objects if d["kind"] == "Role" and d["metadata"]["name"] == "iha-refresh"]
    assert role["rules"][0]["resourceNames"] == ["iha-inventory", "iha-catalog"]
    (nad,) = [
        d for d in objects if d["kind"] == "Role" and d["metadata"].get("namespace") == "chat"
    ]
    assert nad["rules"][0]["resources"] == ["network-attachment-definitions"]
    for d in objects:
        if d["kind"] == "ClusterRole":
            assert all(r["verbs"] == ["list"] for r in d["rules"])
        if d["kind"] == "ConfigMap":
            assert d["metadata"]["name"] == "iha-refresh-client"
            user = yaml.safe_load(d["data"]["kubeconfig"])["users"][0]["user"]
            assert list(user) == ["tokenFile"]
    with pytest.raises(subprocess.CalledProcessError):
        render(values={"refresh": {"enabled": True, "image": "example/adapter:latest"}})
