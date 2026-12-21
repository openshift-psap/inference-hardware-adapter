"""Review-only adapter. Cluster reads are opt-in; no deployment permissions required."""

from .classes import discover_classes
from .catalog import match_catalog
from .class_review import approve_class, review_classes, revoke_class
from .approvals import ApprovalStore
from .core import adapt
from .documents import StaticBinding, load_yaml
from .inventory import Kubernetes, inventory_document
from .shared import SharedInventory
from .capabilities import match_snapshot

__all__ = [
    "ApprovalStore",
    "approve_class",
    "review_classes",
    "revoke_class",
    "StaticBinding",
    "SharedInventory",
    "adapt",
    "discover_classes",
    "match_catalog",
    "match_snapshot",
    "load_yaml",
    "Kubernetes",
    "inventory_document",
]
