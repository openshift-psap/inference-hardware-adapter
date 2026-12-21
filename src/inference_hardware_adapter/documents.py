"""Strict local inputs for a pre-resolved, administrator-supplied binding."""

from datetime import datetime
import re
from typing import Annotated, Literal

import yaml
from pydantic import (
    AliasChoices,
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    field_validator,
    model_validator,
)

VERSION = "hardware.inference.openshift.io/v1alpha1"
Pin = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
PAIR = "composite.dra.io/gpu-nic-pair"
Slug = Annotated[str, Field(max_length=63, pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")]
Label = Annotated[str, Field(max_length=63, pattern=r"^[A-Za-z0-9]([-A-Za-z0-9_.]*[A-Za-z0-9])?$")]


class _Loader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are not supported")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=deep) for k, _ in node.value]
        if not all(isinstance(k, str) for k in keys) or len(set(keys)) != len(keys):
            raise ValueError("Expected unique string keys")
        return super().construct_mapping(node, deep)


def load_yaml(data: bytes) -> dict:
    try:
        result = yaml.load(data, Loader=_Loader)
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError("Invalid single-document YAML") from exc
    if not isinstance(result, dict):
        raise ValueError("Expected an object")
    return result


def qualified_name(key: str) -> str:
    prefix, sep, name = key.rpartition("/")
    if not re.fullmatch(r"[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?", name):
        raise ValueError("Invalid Kubernetes name")
    if sep and (
        len(prefix) > 253
        or not all(
            re.fullmatch(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?", part) for part in prefix.split(".")
        )
    ):
        raise ValueError("Invalid Kubernetes prefix")
    return key


Resource = Annotated[
    str, Field(pattern=r"^[a-z0-9.-]+/[A-Za-z0-9_.-]+$"), AfterValidator(qualified_name)
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_min_length=1)


class Accelerator(Record):
    vendor: str
    model: str
    variant: str
    interconnect: str


class NetworkRequirement(Record):
    gpudirect: Literal["required", "unconstrained"] = "unconstrained"
    transport: Literal["none", "roce", "ib"]
    portsPerNode: PositiveInt | None = None
    referenceMbps: PositiveInt | None = None
    manualReplay: bool = False

    @model_validator(mode="after")
    def check_transport(self):
        if self.transport == "none" and (
            self.portsPerNode
            or self.referenceMbps
            or self.manualReplay
            or self.gpudirect == "required"
        ):
            raise ValueError("No-network profiles cannot require ports or speed")
        return self


class Port(Record):
    slot: Slug
    nad: Slug | None = None
    interface: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}$")] | None = None
    observedMbps: PositiveInt | None = Field(
        default=None, validation_alias=AliasChoices("observedMbps", "speedMbps")
    )
    advertisedMbps: PositiveInt | None = None
    vfResource: Resource | None = None


class PathMeasurement(Record):
    """A directional payload sample, not a physical port property."""

    sourceNode: Slug
    destinationNode: Slug
    sourceNad: Slug
    destinationNad: Slug
    buffer: Literal["host", "gpu"]
    benchmark: Slug
    observedAt: str
    measuredMbps: PositiveInt

    @model_validator(mode="after")
    def validate_path(self):
        if self.sourceNode == self.destinationNode:
            raise ValueError("Expected distinct nodes for inter-node evidence")
        if datetime.fromisoformat(self.observedAt).tzinfo is None:
            raise ValueError("Measurement time requires a timezone")
        return self


Registration = Literal["dma-buf", "peermem"]


class Transfer(Record):
    registration: Registration
    buffer: Literal["gpu"]
    benchmark: Slug
    observedAt: str
    outcome: Literal["passed", "failed"]
    measuredMbps: PositiveInt | None = None

    @model_validator(mode="after")
    def check_result(self):
        if datetime.fromisoformat(self.observedAt).tzinfo is None:
            raise ValueError("Transfer time requires timezone")
        if (self.outcome == "passed") != (self.measuredMbps is not None):
            raise ValueError("Only passing transfers require a positive payload rate")
        return self


class BoundTransfer(Transfer):
    sourceNode: Slug
    sourceGpu: Slug
    sourceNad: Slug
    destinationNode: Slug
    destinationGpu: Slug
    destinationNad: Slug

    def path(self):
        return (
            self.sourceNode,
            self.sourceGpu,
            self.sourceNad,
            self.destinationNode,
            self.destinationGpu,
            self.destinationNad,
        )


class RegistrationCheck(Record):
    blockers: list[Slug]
    missing: list[Slug]
    diagnostics: list[Slug]


class DirectEvidence(Record):
    transfers: list[BoundTransfer] = Field(default_factory=list)
    reviewDigest: str | None = None
    registration: Registration | None = None
    declared: bool | None = None
    reviewedAt: str | None = None
    checks: dict[Registration, RegistrationCheck]

    @model_validator(mode="after")
    def validate_checks(self):
        if set(self.checks) != {"dma-buf", "peermem"}:
            raise ValueError("Both registration checks required")
        if self.registration and not (self.reviewDigest and self.reviewedAt):
            raise ValueError("Registration requires pinned stack review")
        if self.transfers and not self.registration:
            raise ValueError("Transfers require a reviewed stack")
        if self.declared is not None and (not self.registration or not self.reviewedAt):
            raise ValueError("Declaration requires a dated registration review")
        if self.reviewedAt and datetime.fromisoformat(self.reviewedAt).tzinfo is None:
            raise ValueError("Review requires timezone")
        return self

    def coverage(self, method):
        rows = [t for t in self.transfers if t.registration == method]
        failed = {t.path() for t in rows if t.outcome == "failed"}
        passed = {t.path() for t in rows if t.outcome == "passed"} - failed
        return dict(passedPaths=len(passed), failedPaths=len(failed))

    def status(self, method, required_paths=None):
        check = self.checks[method]
        declaration = self.declared if method == self.registration else None
        if check.blockers:
            return "unsupported"
        coverage = self.coverage(method)
        if coverage["failedPaths"]:
            return "failed"
        if declaration is False:
            return "disabled"
        if check.missing:
            return "unknown"
        if required_paths and coverage["passedPaths"] == required_paths:
            return "validated"
        if declaration is True:
            return "declared"
        return "unknown" if check.diagnostics else "expected"


class Network(Record):
    gpudirect: DirectEvidence | None = None
    mode: Literal["shared", "sriov", "composite"]
    transport: Literal["roce", "ib"]
    allToAll: bool | None = None
    rdma: bool | None = None
    exclusivePorts: bool | None = None
    resource: Resource | None = None
    unitsPerPod: PositiveInt | None = None
    allocatableUnits: PositiveInt | None = None
    ports: list[Port]
    measurements: list[PathMeasurement] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_mapping(self):
        if self.mode == "composite":
            if (
                self.resource
                or self.unitsPerPod
                or self.allocatableUnits
                or self.exclusivePorts is not None
                or self.measurements
                or any(p.interface or p.nad or p.vfResource for p in self.ports)
            ):
                raise ValueError(
                    "Composite driver owns the component devices and network preparation"
                )
        elif any(p.interface is None for p in self.ports):
            raise ValueError("Multus mappings require interface names")
        nads = {port.nad for port in self.ports}
        if any(m.sourceNad not in nads or m.destinationNad not in nads for m in self.measurements):
            raise ValueError("Measurement refers to a nonparticipating attachment")
        if self.mode == "shared" and any(p.vfResource for p in self.ports):
            raise ValueError("Shared mode cannot specify VF resources")
        if self.mode == "sriov" and (self.resource or self.unitsPerPod or self.allocatableUnits):
            raise ValueError("Use dedicated per-port VF bindings")
        return self


class Source(Record):
    recipe: str
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    artifactDigest: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    hardwareDigest: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")] | None = None
    accelerator: Accelerator
    gpuResource: Resource
    network: NetworkRequirement


class Site(Record):
    project: Slug
    nodeType: Slug
    nodeSelector: dict[str, Label] = Field(min_length=1)
    nodes: PositiveInt
    accelerator: Accelerator
    dedicated: bool | None = None
    gpusPerNode: PositiveInt
    domainSizes: list[PositiveInt] | None = None
    allocatableMilliCPU: PositiveInt
    allocatableBytes: PositiveInt
    gpuResource: Resource
    network: Network | None = None

    @field_validator("nodeSelector")
    @classmethod
    def validate_selector(cls, selector):
        for key in selector:
            qualified_name(key)
        if selector.get("inventory.rhaii.io/eligible", "true") != "true":
            raise ValueError("Selector targets an ineligible class")
        return selector

    @model_validator(mode="after")
    def validate_node(self):
        if (self.gpuResource == PAIR) != bool(self.network and self.network.mode == "composite"):
            raise ValueError("Composite allocations require the GPU–NIC pair resource only")
        if self.gpuResource == PAIR and len(self.network.ports) != self.gpusPerNode:
            raise ValueError("Expected one composite pair per GPU")
        if self.domainSizes is not None and sum(self.domainSizes) != self.gpusPerNode:
            raise ValueError("Domain sizes must account for every GPU")
        return self


class SnapshotPins(Record):
    membership: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    evidence: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class StaticBinding(Record):
    apiVersion: Literal["hardware.inference.openshift.io/v1alpha1"]
    kind: Literal["StaticBinding", "DiscoveredBinding"]
    snapshot: SnapshotPins | None = None
    source: Source
    site: Site

    def required_paths(self):
        n = self.site.nodes
        return n * (n - 1) * (self.site.gpusPerNode * len(self.site.network.ports)) ** 2

    @model_validator(mode="after")
    def check_evidence(self):
        if self.site.network and (self.site.network.measurements or self.site.network.gpudirect):
            if self.kind != "DiscoveredBinding" or not self.snapshot:
                raise ValueError("Network evidence requires a snapshot-bound discovery")
        net = self.site.network
        if net and net.gpudirect and net.gpudirect.transfers:
            nads = {p.nad for p in net.ports}
            if None in nads or len(nads) != len(net.ports):
                raise ValueError("Transfers require unique attachments")
            for t in net.gpudirect.transfers:
                if t.sourceNode == t.destinationNode or {t.sourceNad, t.destinationNad} - nads:
                    raise ValueError("Invalid transfer path")
                for alias, prefix, count in (
                    (t.sourceNode, "node", self.site.nodes),
                    (t.destinationNode, "node", self.site.nodes),
                    (t.sourceGpu, "gpu", self.site.gpusPerNode),
                    (t.destinationGpu, "gpu", self.site.gpusPerNode),
                ):
                    if (
                        not re.fullmatch(prefix + r"-(0|[1-9][0-9]*)", alias)
                        or int(alias.split("-")[1]) >= count
                    ):
                        raise ValueError("Unknown endpoint alias")
        return self
