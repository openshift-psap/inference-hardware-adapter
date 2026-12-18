"""Runtime evidence for catalog suggestions, independent of hardware approvals."""

import re

from .inventory import InventoryError, list_objects

DSC_GROUP = "/apis/datasciencecluster.opendatahub.io"


def _minor(version):
    match = re.fullmatch(r"v?(\d{1,5})\.(\d{1,5})(?:\.\d{1,5})?", version or "")
    return tuple(map(int, match.groups())) if match else None


def discover_rhoai(reader):
    """Use the Ready product release, not a CSV, cluster name, or recipe version."""
    try:
        version = reader.get(DSC_GROUP)["preferredVersion"]["version"]
        if not re.fullmatch(r"v[1-9]\d*(?:(?:alpha|beta)\d+)?", version):
            return {"state": "unknown"}
        rows = list_objects(reader, f"{DSC_GROUP}/{version}/datascienceclusters")
        if not rows:
            return {"state": "absent"}
        if len(rows) != 1 or rows[0]["metadata"].get("deletionTimestamp"):
            return {"state": "unknown"}
        status = rows[0]["status"]
        if status.get("phase") != "Ready":
            return {"state": "not_ready"}
        release = status["release"]
        if not release["name"].startswith(("OpenShift AI", "Red Hat OpenShift AI")) or not _minor(
            release["version"]
        ):
            return {"state": "unknown"}
        return {"state": "ready", "version": release["version"]}
    except InventoryError as exc:
        return {"state": "unknown", "reason": str(exc)}
    except (KeyError, TypeError, AttributeError, ValueError):
        return {"state": "unknown"}


def platform_fit(identity, installed, findings):
    platform, target = identity[2:]
    if platform != "rhoai":
        return "independent"
    actual = installed.get("version")
    running, requested = _minor(actual), _minor(target)
    if not running or not requested:
        findings.add(
            "indeterminate",
            "platform",
            "platform_unverified",
            "Cannot confirm a Ready RHOAI release and recipe target.",
        )
        return "unknown"
    if requested == running:
        return "exact"
    if requested[0] == running[0] and requested < running:
        findings.add(
            "compatible_with_warnings",
            "platform",
            "older_rhoai_recipe",
            f"Recipe targets RHOAI {target}; cluster runs {actual}. Validate compatibility before deployment.",
        )
        return "older"
    findings.add(
        "indeterminate",
        "platform",
        "rhoai_version_mismatch",
        f"Recipe targets RHOAI {target}; compatibility with installed {actual} is unverified.",
    )
    return "unverified"
