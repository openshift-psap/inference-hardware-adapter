"""Conservative pool-wide registration checks over private node observations."""

from datetime import datetime, timezone
import re
from typing import Literal

from .core import digest
from .documents import Record, Registration, SnapshotPins, Transfer
from .inventory import InventoryError, pci_address
from pydantic import PositiveInt


class Build(Record):
    distribution: Literal["mlnx-ofed", "doca-ofed", "inbox"]
    kernel: str
    mlx5Version: str
    mlx5CoreSource: str
    mlx5IbSource: str
    ibCoreSource: str
    uverbsSource: str
    nvidiaVersion: str


class Review(Record):
    snapshot: SnapshotPins
    reviewedAt: str
    build: Build
    registration: Registration
    declared: bool | None = None
    knownFailure: bool = False


class Endpoint(Record):
    nodeUID: str
    gpuUUID: str
    bdf: str
    port: PositiveInt


class Sample(Transfer):
    source: Endpoint
    destination: Endpoint


class Validation(Record):
    snapshot: SnapshotPins
    samples: list[Sample]


def bind_transfers(document, pins, snapshots, devices):
    """Resolve trusted GPU-buffer results against the exact pre-test snapshot set."""
    report = Validation.model_validate(document)
    if report.snapshot.model_dump() != pins or not report.samples:
        raise InventoryError("gpu_validation_snapshot_mismatch")
    nodes = {row["nodeUID"]: row for row in snapshots}
    aliases = {uid: f"node-{i}" for i, uid in enumerate(sorted(nodes))}
    earliest = max(datetime.fromisoformat(row["observedAt"]) for row in snapshots)
    now = datetime.now(timezone.utc)
    result = []
    for sample in report.samples:
        if not earliest <= datetime.fromisoformat(sample.observedAt) <= now:
            raise InventoryError("gpu_validation_time_mismatch")
        if sample.source.nodeUID == sample.destination.nodeUID:
            raise InventoryError("gpu_validation_same_node")
        bound = sample.model_dump(exclude={"source", "destination"}, exclude_none=True)
        for side in ("source", "destination"):
            ep = getattr(sample, side)
            node = nodes.get(ep.nodeUID)
            addr = pci_address(ep.bdf)
            if not node or not addr or addr not in devices:
                raise InventoryError("gpu_validation_endpoint_mismatch")
            ids = sorted(g["uuid"] for g in node["gpus"])
            if ids.count(ep.gpuUUID) != 1 or not ep.gpuUUID.startswith("GPU-"):
                raise InventoryError("gpu_validation_gpu_mismatch")
            if not any(
                pci_address(p.get("bdf")) == addr and p["number"] == ep.port for p in node["ports"]
            ):
                raise InventoryError("gpu_validation_port_mismatch")
            bound[side + "Node"] = aliases[ep.nodeUID]
            bound[side + "Gpu"] = f"gpu-{ids.index(ep.gpuUUID)}"
            bound[side + "Nad"] = devices[addr]
        result.append(bound)
    return sorted(result, key=digest)


def assess(rows, review):
    checks = {}
    for method in ("dma-buf", "peermem"):
        blockers, missing, diagnostics = set(), set(), set()
        if review and review.registration == method and review.knownFailure:
            blockers.add("known-transfer-failure")
        for row, ports in rows:
            stack = row.get("stack", {})
            modules = stack.get("modules", {})
            kernel = stack.get("kernel", "")
            version = modules.get("nvidia", {}).get("version")
            required = ["nvidia", "mlx5_core", "mlx5_ib", "ib_core", "ib_uverbs"]
            if method == "peermem":
                required.append("nvidia_peermem")
                peer = modules.get("nvidia_peermem", {}).get("version")
                if not peer:
                    missing.add("peer-version")
                elif version and version != peer:
                    blockers.add("peer-version-mismatch")
            else:
                flavor = stack.get("nvidiaFlavor")
                if flavor == "proprietary":
                    blockers.add("closed-driver")
                elif flavor != "open":
                    missing.add("open-driver")
                match = re.match(r"^(\d+)\.(\d+)(?:\.|$)", kernel)
                if not match:
                    missing.add("kernel")
                elif tuple(map(int, match.groups())) < (5, 12):
                    blockers.add("kernel-before-5-12")
            for name in required:
                if modules.get(name, {}).get("state") != "live":
                    missing.add(name.replace("_", "-") + "-live")
            if review is None:
                missing.add("ofed-provenance")
            else:
                build = review.build
                if (
                    kernel != build.kernel
                    or version != build.nvidiaVersion
                    or modules.get("mlx5_core", {}).get("version") != build.mlx5Version
                    or any(
                        modules.get(name, {}).get("srcversion") != expected
                        for name, expected in (
                            ("mlx5_core", build.mlx5CoreSource),
                            ("mlx5_ib", build.mlx5IbSource),
                            ("ib_core", build.ibCoreSource),
                            ("ib_uverbs", build.uverbsSource),
                        )
                    )
                ):
                    missing.add("unmatched-build")
                elif build.distribution == "inbox":
                    blockers.add("inbox-only")
            if row["scope"] == "guest":
                diagnostics.add("physical-acs-hidden")
            if any(
                g.get("model")
                not in ("NVIDIA H200", "NVIDIA H100 80GB HBM3", "NVIDIA H100", "NVIDIA B200")
                for g in row["gpus"]
            ):
                missing.add("gpu-support-unverified")
            for gpu in row["gpus"]:
                for port in ports:
                    gpu_path = gpu.get("ancestry", [])
                    nic_path = port.get("ancestry", [])
                    if gpu_path and nic_path and gpu_path[0] != nic_path[0]:
                        diagnostics.add("cross-root-path")
            for devices, driver in ((row["gpus"], "nvidia"), (ports, "mlx5_core")):
                if not devices:
                    missing.add("device-inventory")
                for dev in devices:
                    if not dev.get("driver"):
                        missing.add("driver-binding")
                    elif dev["driver"] != driver:
                        blockers.add("driver-mismatch")
                    if driver == "mlx5_core" and dev.get("verbsVisible") is not True:
                        missing.add("verbs-visibility")
                    path = dev.get("ancestry", [])
                    if len(path) < 2 or path[-1] != dev.get("bdf"):
                        diagnostics.add("incomplete-pci-path")
                    for bridge in path[:-1]:
                        if bridge.startswith("pci"):
                            continue
                        acs = dev.get("acs", {}).get(bridge)
                        if acs != "clear":
                            diagnostics.add("acs-redirect" if acs == "redirect" else "acs-unknown")
        checks[method] = dict(
            blockers=sorted(blockers), missing=sorted(missing), diagnostics=sorted(diagnostics)
        )
    result = {"checks": checks}
    if review:
        result["reviewDigest"] = digest(review.model_dump())
        result.update(
            review.model_dump(exclude={"snapshot", "build", "knownFailure"}, exclude_none=True)
        )
    return result


def apply_review(network, rows, pins, document):
    review = Review.model_validate(document) if document is not None else None
    if review and review.snapshot.model_dump() != pins:
        raise InventoryError("gpudirect_snapshot_mismatch")
    network["gpudirect"] = assess(rows, review)
