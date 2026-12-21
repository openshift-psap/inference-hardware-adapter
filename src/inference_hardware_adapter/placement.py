"""Resolve equality and required label affinity within a trusted pool."""

import re
from copy import deepcopy
from itertools import product
from math import prod

from .core import digest
from .documents import qualified_name
from .inventory import InventoryError, list_objects


def validate_selector(terms):
    if not isinstance(terms, dict):
        raise ValueError("Expected a nodeSelector label map")
    for key, value in terms.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("Selector keys and values must be strings")
        qualified_name(key)
        if value and not re.fullmatch(r"[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?", value):
            raise ValueError("Invalid selector value")
    return terms


def _matches(labels, terms):
    return all(labels.get(k) == v for k, v in terms.items())


REQUIRED = "requiredDuringSchedulingIgnoredDuringExecution"
ROLES = {"aggregate", "leader", "worker"}
MAX_TERMS = 256


def _number(value):
    # Kubernetes parses Gt/Lt operands as signed base-10 int64.
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,63}", value):
        return None
    number = int(value)
    return number if number < 2**63 else None


def _validate_expression(expr):
    if not isinstance(expr, dict) or set(expr) - {"key", "operator", "values"}:
        raise ValueError("Expected a label matchExpression")
    key, op, values = expr.get("key"), expr.get("operator"), expr.get("values", [])
    if not isinstance(key, str) or not isinstance(values, list):
        raise ValueError("Expected a label key and string values list")
    qualified_name(key)
    for value in values:
        validate_selector({key: value})
    if op in ("In", "NotIn") and values:
        return
    if op in ("Exists", "DoesNotExist") and not values:
        return
    if op in ("Gt", "Lt") and len(values) == 1 and _number(values[0]) is not None:
        return
    raise ValueError("Invalid required node affinity operator or values")


def validate_affinity(required):
    if not isinstance(required, dict) or set(required) != {"nodeSelectorTerms"}:
        raise ValueError("Expected required node affinity with nodeSelectorTerms")
    terms = required["nodeSelectorTerms"]
    if not isinstance(terms, list) or not terms or len(terms) > MAX_TERMS:
        raise ValueError(f"Expected 1 to {MAX_TERMS} nodeSelectorTerms")
    for term in terms:
        if not isinstance(term, dict) or set(term) - {"matchExpressions"}:
            raise ValueError("Only label matchExpressions are supported")
        expressions = term.get("matchExpressions", [])
        if not isinstance(expressions, list):
            raise ValueError("Expected a matchExpressions list")
        for expr in expressions:
            _validate_expression(expr)
    return required


def _expression_matches(labels, expr):
    key, op, values = expr["key"], expr["operator"], expr.get("values", [])
    value = labels.get(key)
    if op == "In":
        return value in values
    if op == "NotIn":
        return value not in values
    if op == "Exists":
        return key in labels
    if op == "DoesNotExist":
        return key not in labels
    number = _number(value)
    if number is None:
        return False
    threshold = int(values[0])
    return number > threshold if op == "Gt" else number < threshold


def _combined_terms(pod, common, specific):
    groups = []
    if "affinity" in pod:
        affinity = pod["affinity"]
        if not isinstance(affinity, dict) or set(affinity) != {"nodeAffinity"}:
            raise ValueError("Only required node affinity is supported")
        node = affinity["nodeAffinity"]
        if not isinstance(node, dict) or set(node) != {REQUIRED}:
            raise ValueError("Only required node affinity is supported")
        groups.append(validate_affinity(node[REQUIRED])["nodeSelectorTerms"])
    groups.extend(rule["nodeSelectorTerms"] for rule in (common, specific) if rule is not None)
    if not groups:
        return None
    # AND of OR groups: distribute without widening any source constraint.
    if prod(map(len, groups)) > MAX_TERMS:
        raise ValueError(f"Combined required affinity exceeds {MAX_TERMS} terms")
    return [
        {
            "matchExpressions": [
                deepcopy(expr) for term in branch for expr in term["matchExpressions"]
            ]
        }
        for branch in product(*groups)
        # Kubernetes empty terms match no nodes, even when ANDed with another rule.
        if all(term.get("matchExpressions") for term in branch)
    ]


class Placement:
    """Request-local node evidence, shared by all entries in a catalog pass."""

    def __init__(
        self,
        reader=None,
        node_selector=None,
        role_selectors=None,
        required_affinity=None,
        role_affinities=None,
    ):
        self.reader = reader
        self.common = validate_selector({} if node_selector is None else node_selector)
        self.roles = {} if role_selectors is None else role_selectors
        self.affinity = None if required_affinity is None else validate_affinity(required_affinity)
        self.role_affinities = {} if role_affinities is None else role_affinities
        if any(
            not isinstance(mapping, dict) or set(mapping) - ROLES
            for mapping in (self.roles, self.role_affinities)
        ):
            raise ValueError("Unsupported placement role")
        for rule in self.role_affinities.values():
            validate_affinity(rule)
        for terms in self.roles.values():
            validate_selector(terms)
        self.pools = {}
        self.labels = None
        self.captured_keys = None

    def register(self, selector, members):
        if selector:
            self.pools[digest(selector)] = {digest(m["uid"]): m for m in members}

    def _labels(self):
        # A GPU-only list cannot tell a subset from partial overlap with
        # non-GPU nodes. Fetch once, only if extra constraints need resolving.
        if self.labels is None:
            self.labels = {}
            try:
                nodes = list_objects(self.reader, "/api/v1/nodes")
                for node in nodes:
                    meta = node["metadata"]
                    uid = meta["uid"]
                    if (
                        not isinstance(uid, str)
                        or not uid
                        or digest(uid) in self.labels
                        or not isinstance(meta["labels"], dict)
                    ):
                        raise ValueError("Incomplete node evidence")
                    self.labels[digest(uid)] = meta["labels"]
            except (InventoryError, KeyError, TypeError, ValueError, AttributeError):
                self.labels = {}
        return self.labels

    def resolve(self, spec, roles, pool, findings):
        """Return effective terms and capacity floors for the supported TP/PP layouts."""
        if not roles:
            return {}
        if (self.roles.keys() | self.role_affinities.keys()) - {role for _, role in roles}:
            findings.add(
                "unsupported",
                "nodeSelector",
                "unsupported_placement_role",
                "A placement constraint names a role absent from this recipe.",
            )
            return {}
        constraints = {}
        affinities = {}
        for key, role in roles:
            try:
                branches = _combined_terms(spec[key], self.affinity, self.role_affinities.get(role))
            except ValueError as exc:
                findings.add(
                    "unsupported", f"{key}.affinity", "unsupported_affinity", str(exc), role
                )
                return {}
            if branches is not None:
                if not branches:
                    findings.add(
                        "incompatible",
                        f"{key}.affinity",
                        "selector_no_overlap",
                        "Empty node selector terms match no nodes.",
                        role,
                    )
                    return {}
                affinities[role] = branches
            terms = {}
            for source in (
                validate_selector(spec[key].get("nodeSelector", {})),
                self.common,
                self.roles.get(role, {}),
            ):
                for k, v in source.items():
                    if pool.get(k, v) != v or terms.get(k, v) != v:
                        findings.add(
                            "incompatible",
                            f"{key}.nodeSelector",
                            "selector_conflict",
                            f"Conflicting node selector values for {k}.",
                            role,
                        )
                        return {}
                    terms[k] = v
            constraints[role] = terms
        if not affinities and all(_matches(pool, terms) for terms in constraints.values()):
            # No selector or a provable superset: the approved pool is unchanged.
            return {}
        members = self.pools.get(digest(pool))
        required_keys = {key for terms in constraints.values() for key in terms}
        required_keys.update(
            expr["key"]
            for branches in affinities.values()
            for branch in branches
            for expr in branch["matchExpressions"]
        )
        complete = self.captured_keys is None or required_keys <= self.captured_keys
        labels = (
            self._labels()
            if complete and members and (self.reader or self.labels is not None)
            else {}
        )
        if (
            not labels
            or {uid for uid, row in labels.items() if _matches(row, pool)} != members.keys()
        ):
            findings.add(
                "indeterminate",
                "nodeSelector",
                "selector_unresolved",
                "Cannot verify selector membership against the approved pool.",
            )
            return {}
        effective = {}
        occupied = set()
        for key, role in roles:
            terms = constraints[role]
            branches = affinities.get(role)
            selected = {
                uid
                for uid, row in labels.items()
                if _matches(row, terms)
                and (
                    branches is None
                    or any(
                        all(_expression_matches(row, expr) for expr in branch["matchExpressions"])
                        for branch in branches
                    )
                )
            }
            eligible = members.keys() & selected
            occupied.update(eligible)
            if not eligible:
                findings.add(
                    "incompatible",
                    f"{key}.nodeSelector",
                    "selector_no_overlap",
                    "No approved node satisfies this role's constraints.",
                    role,
                )
            elif selected - eligible and len(eligible) < len(members):
                findings.add(
                    "compatible_with_warnings",
                    f"{key}.nodeSelector",
                    "selector_partial_overlap",
                    "Only the intersection with the approved pool will be used.",
                    role,
                )
            effective[role] = dict(
                nodeSelector={**pool, **terms},
                eligibleNodes=len(eligible),
                membership=digest(sorted(eligible)),
                nodeFloor={
                    field: min(members[uid][field] for uid in eligible)
                    for field in ("allocatableMilliCPU", "allocatableBytes")
                }
                if eligible
                else {},
            )
            if branches:
                effective[role]["affinity"] = {
                    "nodeAffinity": {REQUIRED: {"nodeSelectorTerms": branches}}
                }
        # For the supported one or two whole-node roles, nonempty individual
        # sets and sufficient union size are necessary and sufficient.
        if (
            len(roles) == 2
            and len(occupied) < 2
            and all(r["eligibleNodes"] for r in effective.values())
        ):
            findings.add(
                "incompatible",
                "nodes",
                "insufficient_nodes",
                "Leader and worker need two distinct approved nodes after placement constraints.",
            )
        return effective
