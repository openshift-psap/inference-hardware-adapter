"""Shared, versioned inventory. Only administrators write the staging document."""

from datetime import datetime, timezone
import json
import re
import subprocess
from typing import Literal

from pydantic import Field, model_validator
import yaml

from .classes import _discover_classes, composite_pin
from .catalog import _screen, render_candidate
from .capabilities import export_capabilities
from .class_review import class_blockers
from .core import SHARED_NIC_ADVISORY, Findings, digest
from .documents import (
    PAIR,
    VERSION,
    Label,
    Network,
    Pin,
    Record,
    Resource,
    Slug,
    load_yaml,
    qualified_name,
)
from .inventory import InventoryError, inspect_network_nads, pci_address
from .infrastructure import Infrastructure, Provider
from .placement import Placement

INVENTORY = ("iha-inventory", "inventory.yaml")
STAGE = ("iha-staged", "bindings.yaml")
CATALOG = ("iha-catalog", "catalog.yaml")


class Fabric(Record):
    project: Slug
    fabricGroup: Slug
    allToAll: bool


class SharedNetwork(Fabric):
    resource: Resource
    unitsPerPod: int = Field(gt=0)
    nads: list[Slug] = Field(min_length=1)
    exclusivePorts: bool | None = None


class Binding(Record):
    classId: Pin
    formFactor: str = Field(pattern=r"^(SXM[0-9]*|PCIE)$")
    infrastructure: Provider | None = None
    sharedRoce: SharedNetwork | None = None
    compositeRoce: Fabric | None = None

    @model_validator(mode="after")
    def one_network_strategy(self):
        if self.sharedRoce and self.compositeRoce:
            raise ValueError("Select either sharedRoce or compositeRoce, never both")
        return self


class NamedBinding(Binding):
    name: Slug


class Stage(Record):
    apiVersion: Literal[VERSION]
    kind: Literal["HardwareBinding"]
    bindings: list[NamedBinding]

    @model_validator(mode="after")
    def unique(self):
        for key in ("name", "classId"):
            if len({getattr(b, key) for b in self.bindings}) != len(self.bindings):
                raise ValueError("Duplicate binding name or class")
        return self


class Approval(Record):
    revision: Pin
    approvedAt: str


class Decision(Approval):
    binding: Binding
    active: bool
    withheldReasons: list[Label] = Field(default_factory=list)
    # Only carried forward from an explicitly approved standard GPU binding.
    gpuApproval: Approval | None = None
    networkWithheldReasons: list[Label] | None = None

    def published_revision(self):
        if self.networkWithheldReasons and self.gpuApproval:
            return self.gpuApproval.revision
        return self.revision


class Inventory(Record):
    apiVersion: Literal[VERSION]
    kind: Literal["HardwareInventory"]
    snapshots: list[dict]
    applied: dict[Slug, Decision]
    refreshedAt: str | None = None


class NodeType(Record):
    name: Slug
    nodeSelector: dict[str, Label] = Field(min_length=1)
    infrastructure: Infrastructure | None = None

    @model_validator(mode="after")
    def validate_keys(self):
        for key in self.nodeSelector:
            qualified_name(key)
        if self.infrastructure and self.infrastructure.instanceType != self.nodeSelector.get(
            "node.kubernetes.io/instance-type"
        ):
            raise ValueError("Catalog instance type differs from selector")
        return self


class Publication(Record):
    revision: Pin


class Catalog(Record):
    apiVersion: Literal[VERSION] = VERSION
    kind: Literal["NodeTypeCatalog"] = "NodeTypeCatalog"
    nodeTypes: list[NodeType]
    metadata: Publication | None = None

    @model_validator(mode="after")
    def validate_names(self):
        if len({t.name for t in self.nodeTypes}) != len(self.nodeTypes):
            raise ValueError("Duplicate node type")
        return self


class ConfigMaps:
    """Use only named GET and resourceVersion-guarded replace on installed objects."""

    def __init__(self, reader, namespace):
        if not re.fullmatch(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?", namespace):
            raise InventoryError("invalid_namespace")
        self.reader = reader
        self.namespace = namespace

    def read(self, key):
        name, field = key
        obj = self.reader.get(f"/api/v1/namespaces/{self.namespace}/configmaps/{name}")
        meta = obj["metadata"]
        if (
            meta["name"] != name
            or meta["namespace"] != self.namespace
            or not meta.get("resourceVersion")
            or meta.get("deletionTimestamp")
        ):
            raise InventoryError("invalid_configmap_identity")
        doc = load_yaml(obj["data"][field].encode())
        if doc.get("apiVersion") != VERSION or not doc.get("kind"):
            raise InventoryError("invalid_document_version")
        return obj, doc

    def prepare(self, key, obj, document):
        name, field = key
        if key not in (INVENTORY, CATALOG) or obj["metadata"]["name"] != name:
            raise InventoryError("invalid_write_target")
        raw = document.model_dump(exclude_none=True)
        text = yaml.safe_dump(raw, sort_keys=False)
        if load_yaml(text.encode()) != raw:
            raise InventoryError("configmap_roundtrip_failed")
        data = {**obj["data"], field: text}
        if sum(len(v.encode()) for v in data.values()) > 1024 * 1024:
            raise InventoryError("configmap_too_large")
        return {**obj, "data": data}

    def replace(self, obj):
        try:
            proc = subprocess.run(
                [
                    self.reader.executable,
                    f"--kubeconfig={self.reader.kubeconfig}",
                    "--request-timeout=20s",
                    "-n",
                    self.namespace,
                    "replace",
                    "-f",
                    "-",
                    "-o",
                    "json",
                ],
                input=json.dumps(obj).encode(),
                capture_output=True,
                timeout=25,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise InventoryError(
                "configmap_conflict"
                if b"conflict" in exc.stderr.lower()
                else "configmap_write_failed"
            ) from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise InventoryError("configmap_write_failed") from exc
        return json.loads(proc.stdout)


def _composite_network(candidate, snapshots, issues):
    offer = candidate["allocations"].get("composite", {})
    count = candidate["hardware"]["gpusPerNode"]
    if (
        offer.get("resource") != PAIR
        or offer.get("pairs") != count
        or offer.get("endpointMatch") is not True
        or len(snapshots) != candidate["nodes"]
    ):
        issues.add("unverified_composite_pairs")
        return None
    rates = [[] for _ in range(count)]
    for row in snapshots:
        # Only the NICs in the verified ResourceSlice pairs participate.
        # No interface names, NADs or additional requests come from these slots.
        ports = {pci_address(p.get("bdf")): p for p in row["ports"]}
        for i, (_, nic) in enumerate(row["compositePairs"]):
            rate = ports[nic].get("rateMbps")
            if type(rate) is int and rate > 0:
                rates[i].append(rate)
    return Network(
        mode="composite",
        transport="roce",
        rdma=True,
        allToAll=True,
        ports=[
            dict(
                slot=f"pair-{i}",
                observedMbps=min(values) if len(values) == len(snapshots) else None,
            )
            for i, values in enumerate(rates)
        ],
    )


def _network_evidence(reader, network, candidate, snapshots, issues):
    shared = candidate["allocations"].get("shared", {})
    pools = shared.get("unitsByResource", {})
    if shared.get("wholeNodeOnly") is not True:
        issues.add("whole_node_gpu_required")
    if pools.get(network.resource, 0) < network.unitsPerPod:
        issues.add("insufficient_shared_units")
    if len(set(network.nads)) != len(network.nads):
        issues.add("duplicate_attachment")
    ports = [
        dict(slot=f"p{i}", interface=f"rail{i}", nad=name) for i, name in enumerate(network.nads)
    ]
    net = Network(
        mode="shared",
        transport="roce",
        ports=ports,
        resource=network.resource,
        unitsPerPod=network.unitsPerPod,
        allocatableUnits=pools.get(network.resource) or None,
        allToAll=network.allToAll,
        exclusivePorts=network.exclusivePorts,
        rdma=True,
    )
    findings = Findings()
    pins, devices = inspect_network_nads(reader, network.project, net, findings)
    issues.update(reason["code"] for _, reason in findings.rows)
    by_nad = {port.nad: port for port in net.ports}
    for addr, nad in devices.items():
        rates = []
        for row in snapshots:
            matching = [p for p in row["ports"] if pci_address(p.get("bdf")) == addr]
            if (
                len(matching) != 1
                or matching[0].get("state") != "ACTIVE"
                or matching[0].get("layer") != "Ethernet"
            ):
                issues.add("unverified_port")
                continue
            rate = matching[0].get("rateMbps")
            if type(rate) is int and rate > 0:
                rates.append(rate)
        if rates and len(rates) == len(snapshots):
            by_nad[nad].observedMbps = min(rates)
    # Only the selected policy, resources and participating ports are in scope.
    evidence = sorted(
        digest(
            [
                row["nodeUID"],
                row["sharedPools"].get(network.resource),
                sorted(
                    (p for p in row["ports"] if pci_address(p.get("bdf")) in devices), key=digest
                ),
                row.get("stack"),
            ]
        )
        for row in snapshots
    )
    return pins, net, digest([evidence, net.allocatableUnits])


def _approved_hardware(candidate, network):
    """When port inventories differ, use only slots verified on every member."""
    hardware = candidate["hardware"]
    if not network or hardware["rdmaPorts"] is not None:
        return hardware
    return dict(
        hardware,
        rdmaPorts=[
            dict(layer="Ethernet", state="ACTIVE", observedMbps=p.observedMbps, count=1)
            for p in network.ports
        ],
    )


def _binding_data(binding):
    # Preserve the original serialized shape of Alpha 5 decisions.
    data = binding.model_dump(exclude={"infrastructure", "compositeRoce"})
    if binding.compositeRoce:
        data["compositeRoce"] = binding.compositeRoce.model_dump()
    if binding.infrastructure:
        data["infrastructure"] = binding.infrastructure.model_dump()
    return data


def _gpu_revision(name, binding, candidate, *, legacy=False):
    key = "legacyClassId" if legacy else "classId"
    revision = "legacyRevision" if legacy else "revision"
    base = _binding_data(binding)
    base.update(classId=candidate[key], sharedRoce=None)
    return digest([name, base, candidate[revision], {}, []])


def _evaluate(reader, bindings, inventory, placement=None):
    report, members = _discover_classes(
        reader, inventory.snapshots, retain_retired=True, placement=placement
    )
    classes = {c["classId"]: c for c in report["classes"]}
    for c in report["classes"]:
        if "legacyClassId" in c:
            classes[c["legacyClassId"]] = c
    rows = {}
    networks = {}
    for name, b in sorted(bindings.items()):
        candidate = classes.get(b.classId)
        issues = set()
        pins = {}
        network_pin = None
        gpu_revision = None
        legacy = candidate and b.classId != candidate["classId"]
        if not candidate:
            issues.add("class_missing")
        else:
            issues.update(class_blockers(candidate))
            if not b.compositeRoce and "devicePlugin" not in candidate["allocations"]:
                issues.add("standard_gpu_required")
            if candidate["hardware"]["formFactor"] not in (None, b.formFactor):
                issues.add("form_factor_conflict")
            if b.infrastructure:
                detected = candidate.get("infrastructure")
                if not detected:
                    issues.add("unverified_infrastructure_provider")
                elif detected["provider"] != b.infrastructure.provider:
                    issues.add("infrastructure_provider_mismatch")
            snapshots = members[candidate["classId"]]
            if not issues and not b.compositeRoce:
                gpu_revision = _gpu_revision(name, b, candidate)
            fabric = b.sharedRoce or b.compositeRoce
            if fabric:
                if not fabric.allToAll:
                    issues.add("unconfirmed_fabric")
                if candidate["nodes"] < 2:
                    issues.add("insufficient_nodes")
            if b.compositeRoce:
                networks[name] = _composite_network(candidate, snapshots, issues)
                network_pin = composite_pin(snapshots)
            elif b.sharedRoce:
                try:
                    pins, networks[name], network_pin = _network_evidence(
                        reader, b.sharedRoce, candidate, snapshots, issues
                    )
                except (InventoryError, ValueError, KeyError, TypeError, AttributeError):
                    issues.add("attachment_lookup_failed")
        if network_pin and not legacy:
            pins = [pins, network_pin]
        evidence = candidate and candidate["legacyRevision" if legacy else "revision"]
        revision = digest([name, _binding_data(b), evidence, pins, sorted(issues)])
        rows[name] = dict(revision=revision, blockers=sorted(issues))
        if gpu_revision:
            rows[name]["gpuRevision"] = gpu_revision
            old = inventory.applied.get(name)
            if (
                old
                and old.binding.classId == candidate.get("legacyClassId")
                and old.revision == _gpu_revision(name, b, candidate, legacy=True)
            ):
                rows[name]["verifiedLegacyGpu"] = True
        if legacy:
            rows[name]["replacementClassId"] = candidate["classId"]
        if b.sharedRoce and not b.sharedRoce.exclusivePorts and not issues:
            rows[name]["warnings"] = [
                dict(code="external_nic_coordination", message=SHARED_NIC_ADVISORY)
            ]
    return report, classes, rows, networks


def _now():
    return datetime.now(timezone.utc).isoformat()


def _pool_id(classes, binding):
    return classes.get(binding.classId, {}).get("classId", binding.classId)


def _check_unique_pools(classes, bindings):
    # Never allow legacy and stable IDs to publish the same devices twice.
    if len({_pool_id(classes, b) for b in bindings.values()}) != len(bindings):
        raise InventoryError("ambiguous_published_binding")


def _withheld(decision, row):
    if row["blockers"]:
        return row["blockers"]
    if decision.revision != row["revision"]:
        return ["revision_changed"]
    return decision.networkWithheldReasons


def _gpu_current(decision, row):
    return (
        decision.active
        and decision.binding.sharedRoce is not None
        and decision.gpuApproval is not None
        and decision.gpuApproval.revision == row.get("gpuRevision")
    )


def _retain_gpu(before, after, row):
    if not before or not before.active or not after.sharedRoce:
        return None
    if _gpu_current(before, row):
        return before.gpuApproval
    if before.revision == row.get("gpuRevision") or row.get("verifiedLegacyGpu"):
        return Approval(revision=row["gpuRevision"], approvedAt=before.approvedAt)
    return None


def _change(before, after, row):
    if after is None:
        return "remove"
    if before is None:
        return "add"
    if not before.active or before.networkWithheldReasons:
        return "restore"
    if before.binding != after:
        return "edit"
    if before.revision != row["revision"]:
        return "revalidate"
    return "unchanged"


def _node_type(name, binding, candidate):
    return NodeType(
        name=name,
        nodeSelector=candidate["selector"],
        infrastructure=candidate["infrastructure"] if binding.infrastructure else None,
    )


def _publication(entries, applied):
    pins = [(entry.name, applied[entry.name].published_revision()) for entry in entries]
    return Catalog(nodeTypes=entries, metadata=Publication(revision=digest(pins)))


class SharedInventory:
    def __init__(self, reader, namespace):
        self.reader = reader
        self.maps = ConfigMaps(reader, namespace)

    def catalog(self):
        return Catalog.model_validate(self.maps.read(CATALOG)[1]).model_dump(exclude_none=True)

    def _current(self, placement):
        """Recheck the last publication against live evidence; never consult draft edits."""
        published = self.catalog()
        inventory = Inventory.model_validate(self.maps.read(INVENTORY)[1])
        names = [e["name"] for e in published["nodeTypes"]]
        if names and (
            not set(names) <= inventory.applied.keys()
            or published.get("metadata", {}).get("revision")
            != digest([(n, inventory.applied[n].published_revision()) for n in names])
        ):
            raise InventoryError("publication_revision_mismatch")
        bindings = {name: d.binding for name, d in inventory.applied.items()}
        report, classes, rows, networks = _evaluate(self.reader, bindings, inventory, placement)
        _check_unique_pools(classes, {n: bindings[n] for n in names})
        current = []
        network_withheld = {}
        for entry in published["nodeTypes"]:
            name = entry["name"]
            saved = inventory.applied.get(name)
            if not saved or not saved.active:
                continue
            reasons = _withheld(saved, rows[name])
            if reasons:
                if not _gpu_current(saved, rows[name]):
                    continue
                network_withheld[name] = reasons
            candidate = classes[saved.binding.classId]
            expected = _node_type(name, saved.binding, candidate)
            if expected.model_dump(exclude_none=True) != entry:
                continue
            fabric = saved.binding.sharedRoce or saved.binding.compositeRoce
            network = None if reasons else networks.get(name)
            current.append(
                dict(
                    candidate,
                    nodeType=name,
                    hardware=_approved_hardware(candidate, network),
                    infrastructure=entry.get("infrastructure"),
                    approvedNetwork=network,
                    networkProject=fabric.project if fabric and not reasons else None,
                    approvalBlockers=[],
                    localApproval=dict(
                        state="approved",
                        decisionId=saved.gpuApproval.revision if reasons else saved.revision,
                        formFactor=saved.binding.formFactor,
                    ),
                )
            )
        report["classes"] = current
        report["networkWithheld"] = network_withheld
        report["withheld"] = sorted(set(bindings) - {c["nodeType"] for c in current})
        report["publicationRevision"] = published.get("metadata", {}).get("revision")
        return report

    def export_capabilities(self, *, include_labels=()):
        """Capture verified published capabilities for disconnected recommendation."""
        placement = Placement(self.reader)
        return export_capabilities(self._current(placement), placement, include_labels)

    def match(
        self,
        catalog,
        *,
        project=None,
        node_selector=None,
        role_selectors=None,
        required_affinity=None,
        role_affinities=None,
    ):
        placement = Placement(
            self.reader, node_selector, role_selectors, required_affinity, role_affinities
        )
        report = self._current(placement)
        result = _screen(catalog, self.reader, report, project=project, placement=placement)
        result["project"] = project
        result["withheld"] = report["withheld"]
        if report["networkWithheld"]:
            result["networkWithheld"] = report["networkWithheld"]
        result["publicationRevision"] = report["publicationRevision"]
        return result

    def render(
        self,
        catalog,
        *,
        recipe,
        node_type,
        project,
        replay_ports=None,
        expected_revision=None,
        node_selector=None,
        role_selectors=None,
        required_affinity=None,
        role_affinities=None,
        expected_placement=None,
    ):
        placement = Placement(
            self.reader, node_selector, role_selectors, required_affinity, role_affinities
        )
        report = self._current(placement)
        selected = [c for c in report["classes"] if c["nodeType"] == node_type]
        if len(selected) != 1:
            raise InventoryError(
                "binding_withheld" if node_type in report["withheld"] else "missing_binding"
            )
        candidate = selected[0]
        if (
            expected_revision is not None
            and expected_revision != candidate["localApproval"]["decisionId"]
        ):
            raise InventoryError("revision_changed")
        result = render_candidate(
            catalog,
            self.reader,
            candidate,
            recipe=recipe,
            project=project,
            replay_ports=replay_ports,
            publication=report["publicationRevision"],
            placement=placement,
            expected_placement=expected_placement,
        )
        if self.catalog().get("metadata", {}).get("revision") != report["publicationRevision"]:
            raise InventoryError("publication_revision_mismatch")
        return result

    def _review(self):
        obj, raw = self.maps.read(INVENTORY)
        inventory = Inventory.model_validate(raw)
        stage = Stage.model_validate(self.maps.read(STAGE)[1])
        bindings = {
            b.name: Binding.model_validate(b.model_dump(exclude={"name"})) for b in stage.bindings
        }
        report, classes, rows, _ = _evaluate(self.reader, bindings, inventory)
        _check_unique_pools(classes, bindings)
        prior_by_pool = {_pool_id(classes, d.binding): d for d in inventory.applied.values()}
        changes = []
        for name in sorted(set(bindings) | set(inventory.applied)):
            before = inventory.applied.get(name)
            after = bindings.get(name)
            row = rows.get(name, {})
            change = dict(
                name=name,
                action=_change(before, after, row),
                previous=before.model_dump(exclude_none=True) if before else None,
                proposed=after.model_dump(exclude_none=True) if after else None,
                **row,
            )
            if after:
                same_pool = prior_by_pool.get(_pool_id(classes, after))
                if any(
                    previous and bool(previous.binding.compositeRoce) != bool(after.compositeRoce)
                    for previous in (before, same_pool)
                ):
                    change["draMigration"] = True
                if _retain_gpu(before, after, row):
                    change["retainsGpuApproval"] = True
            changes.append(change)
        review = dict(
            apiVersion=VERSION,
            kind="HardwareBindingReview",
            changes=changes,
            revision=digest([obj["metadata"]["uid"], changes]),
            classes=report["classes"],
            skipped=report["skipped"],
            providerErrors=report["providerErrors"],
        )
        return obj, inventory, classes, bindings, rows, review

    def review(self):
        return self._review()[-1]

    def _publish(self, catalog_obj, obj, inventory, classes):
        entries = [
            _node_type(name, d.binding, classes[d.binding.classId])
            for name, d in sorted(inventory.applied.items())
            if d.active
        ]
        # Keep only unaffected, previously published decisions during the write.
        old = Inventory.model_validate(load_yaml(obj["data"][INVENTORY[1]].encode()))
        prior = Catalog.model_validate(load_yaml(catalog_obj["data"][CATALOG[1]].encode()))
        keep = [
            e
            for e in entries
            if e in prior.nodeTypes
            and e.name in old.applied
            and old.applied[e.name].active
            and old.applied[e.name].published_revision()
            == inventory.applied[e.name].published_revision()
        ]
        updated = self.maps.prepare(INVENTORY, obj, inventory)
        catalog = self.maps.prepare(CATALOG, catalog_obj, _publication(entries, inventory.applied))
        interim = self.maps.replace(
            self.maps.prepare(CATALOG, catalog_obj, _publication(keep, inventory.applied))
        )
        self.maps.replace(updated)
        if entries != keep:
            self.maps.replace({**interim, "data": catalog["data"]})
        return [e.name for e in entries]

    def apply(self, revision, *, approve_dra_migration=False):
        catalog_obj, _ = self.maps.read(CATALOG)
        obj, inventory, classes, bindings, rows, review = self._review()
        if review["revision"] != revision:
            raise InventoryError("revision_changed")
        if any(r["blockers"] for r in rows.values()):
            raise InventoryError("binding_has_blockers")
        if not approve_dra_migration and any(c.get("draMigration") for c in review["changes"]):
            raise InventoryError("dra_migration_requires_reapproval")
        now = _now()
        inventory.applied = {
            name: inventory.applied[name]
            if _change(inventory.applied.get(name), b, rows[name]) == "unchanged"
            else Decision(
                binding=b,
                revision=rows[name]["revision"],
                approvedAt=now,
                active=True,
                gpuApproval=_retain_gpu(inventory.applied.get(name), b, rows[name]),
            )
            for name, b in bindings.items()
        }
        return {"published": self._publish(catalog_obj, obj, inventory, classes)}

    def refresh(self, snapshots=None):
        catalog_obj, _ = self.maps.read(CATALOG)
        try:
            obj, raw = self.maps.read(INVENTORY)
            inventory = Inventory.model_validate(raw)
            if snapshots is not None:
                inventory.snapshots = list(snapshots)
            bindings = {name: d.binding for name, d in inventory.applied.items()}
            report, classes, rows, _ = _evaluate(self.reader, bindings, inventory)
            _check_unique_pools(classes, bindings)
        except (InventoryError, ValueError, KeyError, TypeError, AttributeError):
            self.maps.replace(self.maps.prepare(CATALOG, catalog_obj, _publication([], {})))
            raise
        for name, decision in inventory.applied.items():
            row = rows[name]
            reasons = _withheld(decision, row)
            if reasons and _gpu_current(decision, row):
                decision.networkWithheldReasons = reasons
            elif reasons:
                decision.active = False
                decision.withheldReasons = row["blockers"] or ["revision_changed"]
        inventory.refreshedAt = _now()
        published = self._publish(catalog_obj, obj, inventory, classes)
        return dict(
            published=published,
            networkWithheld={
                k: d.networkWithheldReasons
                for k, d in inventory.applied.items()
                if d.active and d.networkWithheldReasons
            },
            withheld=sorted(set(bindings) - set(published)),
            withheldReasons={
                k: d.withheldReasons for k, d in inventory.applied.items() if not d.active
            },
            classes=report["classes"],
            skipped=report["skipped"],
            providerErrors=report["providerErrors"],
        )
