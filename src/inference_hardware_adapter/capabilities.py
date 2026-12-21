"""Portable recommendation evidence. No credentials, deployment bindings or raw device IDs."""

from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import Field, PositiveInt, StringConstraints

from .catalog import _screen
from .core import digest
from .documents import VERSION, Pin, Record, Resource, Slug, qualified_name
from .infrastructure import Infrastructure
from .inventory import InventoryError
from .placement import Placement, _matches, validate_selector
from .platforms import discover_rhoai

Labels = dict[str, Annotated[str, StringConstraints(min_length=0)]]


class Member(Record):
    token: Pin
    labels: Labels
    allocatableMilliCPU: PositiveInt
    allocatableBytes: PositiveInt


class Port(Record):
    observedMbps: PositiveInt | None


class PortGroup(Port):
    count: PositiveInt
    state: str | None
    layer: str | None


class Hardware(Record):
    product: str
    architecture: str | None
    gpusPerNode: PositiveInt
    domainSizes: list[PositiveInt]
    rdmaPorts: list[PortGroup] | None


class Mapping(Record):
    project: Slug
    mode: Literal["shared", "composite"]
    exclusivePorts: bool | None
    ports: list[Port] = Field(min_length=1)


class Capability(Record):
    nodeType: Slug
    classId: Pin
    revision: Pin
    decisionId: Pin
    selector: dict[str, str] = Field(min_length=1)
    hardware: Hardware
    infrastructure: Infrastructure | None
    formFactor: str = Field(pattern=r"^(SXM[0-9]*|PCIE)$")
    gpuResource: Resource | None
    network: Mapping | None
    schedulingTaints: bool
    members: list[Member] = Field(min_length=1)


class Snapshot(Record):
    apiVersion: Literal[VERSION]
    kind: Literal["HardwareCapabilitySnapshot"]
    capturedAt: str
    publicationRevision: Pin | None
    rhoai: dict[str, str]
    labelKeys: list[str]
    outsideLabels: list[Labels]
    classes: list[Capability]


def export_capabilities(report, placement, include_labels):
    classes = report["classes"]
    keys = {qualified_name(k) for k in include_labels}
    keys.update(k for c in classes for k in c["selector"])
    if "kubernetes.io/hostname" in keys:
        raise ValueError("Hostname labels cannot be exported")
    labels = placement._labels() if classes else {}
    projected = {
        token: {k: row[k] for k in sorted(keys) if k in row} for token, row in labels.items()
    }
    remaining = set(projected)
    rows = []
    for c in classes:
        pool = placement.pools[digest(c["selector"])]
        if {t for t, row in projected.items() if _matches(row, c["selector"])} != pool.keys():
            raise InventoryError("snapshot_membership_changed")
        remaining.difference_update(pool)
        net = c["approvedNetwork"]
        rows.append(
            Capability(
                nodeType=c["nodeType"],
                classId=c["classId"],
                revision=c["revision"],
                decisionId=c["localApproval"]["decisionId"],
                selector=c["selector"],
                hardware={k: c["hardware"][k] for k in Hardware.model_fields},
                infrastructure=c["infrastructure"],
                formFactor=c["localApproval"]["formFactor"],
                gpuResource=c["allocations"].get("devicePlugin", {}).get("resource"),
                network=Mapping(
                    project=c["networkProject"],
                    mode=net.mode,
                    exclusivePorts=net.exclusivePorts,
                    ports=[Port(observedMbps=p.observedMbps) for p in net.ports],
                )
                if net
                else None,
                schedulingTaints="review_scheduling_taints" in c["review"],
                members=[
                    Member(
                        token=t,
                        labels=projected[t],
                        allocatableMilliCPU=pool[t]["allocatableMilliCPU"],
                        allocatableBytes=pool[t]["allocatableBytes"],
                    )
                    for t in sorted(pool)
                ],
            )
        )
    # Only distinct label combinations are needed to detect partial overlap.
    outside = {digest(projected[t]): projected[t] for t in remaining}
    platform = discover_rhoai(placement.reader)
    platform.pop("reason", None)
    body = Snapshot(
        apiVersion=VERSION,
        kind="HardwareCapabilitySnapshot",
        capturedAt=datetime.now(timezone.utc).isoformat(),
        publicationRevision=report["publicationRevision"],
        rhoai=platform,
        labelKeys=sorted(keys),
        outsideLabels=[outside[k] for k in sorted(outside)],
        classes=rows,
    ).model_dump()
    return {**body, "snapshotRevision": digest(body)}


def match_snapshot(
    catalog,
    snapshot,
    *,
    project=None,
    node_selector=None,
    role_selectors=None,
    required_affinity=None,
    role_affinities=None,
):
    """Screen a trusted export without a Kubernetes reader or permission to render."""
    body = snapshot.copy()
    revision = body.pop("snapshotRevision", None)
    if digest(body) != revision:
        raise ValueError("Capability snapshot revision mismatch")
    saved = Snapshot.model_validate(body)
    placement = Placement(None, node_selector, role_selectors, required_affinity, role_affinities)
    placement.captured_keys = {qualified_name(k) for k in saved.labelKeys}
    placement.labels = {f"outside-{i}": row for i, row in enumerate(saved.outsideLabels)}
    classes = []
    for field in ("classId", "nodeType"):
        if len({getattr(c, field) for c in saved.classes}) != len(saved.classes):
            raise ValueError("Duplicate capability class")
    for c in saved.classes:
        validate_selector(c.selector)
        pool = {}
        for member in c.members:
            if member.token in placement.labels:
                raise ValueError("Duplicate capability member")
            placement.labels[member.token] = member.labels
            pool[member.token] = member.model_dump()
        placement.pools[digest(c.selector)] = pool
        classes.append(
            dict(
                classId=c.classId,
                nodeType=c.nodeType,
                revision=c.revision,
                selector=c.selector,
                hardware=c.hardware.model_dump(),
                nodes=len(pool),
                nodeFloor={
                    k: min(m[k] for m in pool.values())
                    for k in ("allocatableMilliCPU", "allocatableBytes")
                },
                localApproval=dict(
                    state="approved", decisionId=c.decisionId, formFactor=c.formFactor
                ),
                approvalBlockers=[],
                review=["review_scheduling_taints"] if c.schedulingTaints else [],
                approvedNetwork=c.network,
                networkProject=c.network.project if c.network else None,
                allocations={"devicePlugin": {"resource": c.gpuResource}} if c.gpuResource else {},
            )
        )
    for row in placement.labels.values():
        if not validate_selector(row).keys() <= placement.captured_keys:
            raise ValueError("Unexpected snapshot label")
    for c in saved.classes:
        if {t for t, row in placement.labels.items() if _matches(row, c.selector)} != {
            m.token for m in c.members
        }:
            raise ValueError("Snapshot selector does not identify its members")
    report = dict(classes=classes, rhoai=saved.rhoai, providerErrors={})
    result = _screen(catalog, None, report, project=project, placement=placement)
    return dict(
        result,
        project=project,
        publicationRevision=saved.publicationRevision,
        snapshotRevision=revision,
        capturedAt=saved.capturedAt,
    )
