"""Explicit administrator-only collection. Never called by inventory or preview."""

import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Literal
from uuid import uuid4

from pydantic import field_validator

from .documents import Label, Record, Slug
from .inventory import InventoryError, Kubernetes

# Temporary dependency until the upstream validator ships passive inventory.
FORK_REVISION = "d25ceadc667b32919e862f4674b54d4bfd62acfd"
FORK_IMAGE = (
    "ghcr.io/openshift-psap/rhaii-inventory@sha256:"
    "d9188e6107aa191180d098d40298a6be644a4e3cefa49c9aecfa0df02f364610"
)


class Collection(Record):
    image: str
    namespace: Slug
    scope: Literal["guest", "physical-host"]
    output: Path
    runtime: Slug = "nvidia"
    account: Slug = "default"
    gpu_taint: Label | None = None

    @field_validator("image")
    @classmethod
    def resolve_image(cls, image):
        return FORK_IMAGE if image == "fork" else image

    def pod(self, node):
        if not re.fullmatch(r"[a-z0-9][a-z0-9.:/_-]+@sha256:[0-9a-f]{64}", self.image):
            raise InventoryError("collector_requires_image_digest")
        target = {"key": "metadata.name", "operator": "In", "values": [node["name"]]}
        affinity = {
            "requiredDuringSchedulingIgnoredDuringExecution": {
                "nodeSelectorTerms": [{"matchFields": [target]}]
            }
        }
        pod = {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {
                "labels": {"app.kubernetes.io/name": "rhaii-inventory"},
                "name": "rhaii-inventory-" + uuid4().hex[:16],
                "namespace": self.namespace,
                "annotations": {"openshift.io/required-scc": "restricted-v2"},
            },
            "spec": {
                "affinity": {"nodeAffinity": affinity},
                "runtimeClassName": self.runtime,
                "serviceAccountName": self.account,
                "automountServiceAccountToken": False,
                "enableServiceLinks": False,
                "activeDeadlineSeconds": 90,
                "terminationGracePeriodSeconds": 2,
                "restartPolicy": "Never",
                "securityContext": {
                    "runAsNonRoot": True,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "containers": [
                    {
                        "name": "inventory",
                        "image": self.image,
                        "args": ["--scope", self.scope, "--node-uid", node["uid"]],
                        "env": [
                            {"name": "NVIDIA_VISIBLE_DEVICES", "value": "all"},
                            {"name": "NVIDIA_DRIVER_CAPABILITIES", "value": "utility"},
                        ],
                        "securityContext": {
                            "allowPrivilegeEscalation": False,
                            "readOnlyRootFilesystem": True,
                            "capabilities": {"drop": ["ALL"]},
                        },
                        "resources": {
                            "requests": {"cpu": "50m", "memory": "64Mi"},
                            "limits": {"memory": "256Mi"},
                        },
                    }
                ],
            },
        }
        if self.gpu_taint:
            pod["spec"]["tolerations"] = [
                dict(
                    key="nvidia.com/gpu",
                    operator="Equal",
                    value=self.gpu_taint,
                    effect="NoSchedule",
                )
            ]
        return pod


def command(client: Kubernetes, namespace, *args, data=None):
    try:
        return subprocess.run(
            [
                client.executable,
                f"--kubeconfig={client.kubeconfig}",
                "-n",
                namespace,
                "--request-timeout=20s",
                *args,
            ],
            input=data,
            capture_output=True,
            check=True,
            timeout=25,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise InventoryError(f"collector_{args[0]}_failed") from exc


def collect_one(client, config, node):
    pod = config.pod(node)
    name = pod["metadata"]["name"]
    path = f"/api/v1/namespaces/{config.namespace}/pods/{name}"
    try:
        created = json.loads(
            command(
                client,
                config.namespace,
                "create",
                "-f",
                "-",
                "-o",
                "json",
                data=json.dumps(pod).encode(),
            )
        )
    except (InventoryError, ValueError) as exc:
        raise InventoryError(f"collector_create_failed: check {config.namespace}/{name}") from exc
    uid = created["metadata"]["uid"]

    def current():
        live = client.get(path)
        if live["metadata"]["uid"] != uid:
            raise InventoryError("collector_pod_replaced")
        return live

    try:
        spec = created["spec"]
        if (
            len(spec["containers"]) != 1
            or spec["containers"][0]["image"] != config.image
            or spec.get("hostNetwork")
            or spec.get("volumes")
            or spec.get("initContainers")
            or spec.get("automountServiceAccountToken") is not False
        ):
            raise InventoryError("collector_admission_changed")
        deadline = time.monotonic() + 120
        while True:
            live = current()
            phase = live.get("status", {}).get("phase")
            if phase == "Succeeded":
                break
            if phase == "Failed" or time.monotonic() >= deadline:
                raise InventoryError(f"collector_{phase or 'pending'}: {name}")
            time.sleep(2)
        if live["spec"]["nodeName"] != node["name"]:
            raise InventoryError("collector_wrong_node")
        row = client.get(path + "/log?container=inventory")
        if row.get("nodeUID") != node["uid"] or row.get("scope") != config.scope:
            raise InventoryError("collector_identity_mismatch")
        if (
            config.image.split("@")[-1] == FORK_IMAGE.split("@")[-1]
            and row.get("collectorVersion") != FORK_REVISION
        ):
            raise InventoryError("collector_revision_mismatch")
        row["collectorImage"] = config.image
        return row
    finally:
        try:
            command(
                client,
                config.namespace,
                "delete",
                "--raw",
                path,
                "-f",
                "-",
                data=json.dumps(
                    {"apiVersion": "v1", "kind": "DeleteOptions", "preconditions": {"uid": uid}}
                ).encode(),
            )
        except InventoryError as exc:
            raise InventoryError(
                f"collector_cleanup_failed: check {config.namespace}/{name}"
            ) from exc


def collect(client, config, nodes):
    config.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    rows = []
    for i, node in enumerate(nodes):
        meta = node["metadata"]
        row = collect_one(client, config, meta)
        if client.get("/api/v1/nodes/" + meta["name"])["metadata"]["uid"] != meta["uid"]:
            raise InventoryError("collector_node_replaced")
        rows.append(row)
        with open(
            config.output / f"node-{i}.json",
            "x",
            opener=lambda path, flags: os.open(path, flags, 0o600),
        ) as stream:
            json.dump(row, stream)
    return rows
