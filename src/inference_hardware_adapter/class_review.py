"""Recipe-independent local hardware review. No terminal, HTTP or deployment logic."""

import re

from .classes import _discover_classes, discover_classes
from .inventory import InventoryError


def _summary(record, revision):
    if not record:
        return {"state": "unreviewed"}
    state = record["state"]
    if state == "approved" and record["revision"] != revision:
        state = "stale"
    return dict(
        state=state,
        decisionId=record["decisionId"],
        revision=record["revision"],
        classId=record["classId"],
        formFactor=record["formFactor"],
        updatedAt=record["updatedAt"],
    )


def class_blockers(candidate):
    """Hardware identity only. Allocation and fabric review remain separate."""
    blockers = []
    if not candidate["selector"]:
        blockers.append("selector_not_exclusive")
    if candidate["nodes"] != candidate["readyNodes"]:
        blockers.append("member_not_ready")
    if candidate["hardware"]["domainSizes"] is None:
        blockers.append("missing_peer_topology")
    if "devicePlugin" not in candidate["allocations"] and not candidate["allocations"].get(
        "composite", {}
    ).get("endpointMatch"):
        blockers.append("no_verified_gpu_offer")
    return blockers


def review_classes(reader, store, snapshots=(), *, placement=None):
    """Attach fresh local decisions for the administrator only."""
    report, _ = _discover_classes(reader, snapshots, placement=placement)
    for candidate in report["classes"]:
        record = store.read_class(candidate["classId"])
        revision = candidate["revision"]
        if not record and "legacyClassId" in candidate:
            record = store.read_class(candidate["legacyClassId"])
            revision = candidate["legacyRevision"]
        candidate["approvalBlockers"] = class_blockers(candidate)
        candidate["localApproval"] = _summary(record, revision)
    return report


def approve_class(reader, store, snapshots, *, class_id, revision, form_factor):
    """Re-evaluate the selected hardware instead of trusting a caller-supplied report."""
    report = discover_classes(reader, snapshots)
    candidate = next((c for c in report["classes"] if c["classId"] == class_id), None)
    if not candidate or candidate["revision"] != revision:
        raise InventoryError("revision_changed")
    if class_blockers(candidate):
        raise InventoryError("class_has_blockers")
    if not re.fullmatch(r"SXM[0-9]*|PCIE", form_factor):
        raise InventoryError("invalid_form_factor")
    observed = candidate["hardware"]["formFactor"]
    if observed and observed != form_factor:
        raise InventoryError("form_factor_conflict")
    current = store.read_class(class_id)
    if current and current["state"] == "approved" and current["revision"] == revision:
        if current["formFactor"] != form_factor:
            raise InventoryError("revoke_before_replacing_declaration")
        return _summary(current, revision)
    return _summary(store._save_class(class_id, revision, form_factor, "approved"), revision)


def revoke_class(store, *, class_id, decision_id):
    """Revoke an exact decision even if the cluster is unavailable."""
    record = store.read_class(class_id)
    if not record or record["state"] != "approved" or record["decisionId"] != decision_id:
        raise InventoryError("class_decision_changed")
    revision = record["revision"]
    return _summary(
        store._save_class(class_id, revision, record["formFactor"], "revoked"), revision
    )
