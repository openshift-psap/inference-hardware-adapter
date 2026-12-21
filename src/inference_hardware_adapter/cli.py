"""Review deployment adaptations and hardware evidence."""

import argparse
import json
from pathlib import Path
import sys

import yaml
from pydantic import ValidationError

from .approvals import ApprovalStore, review
from .catalog import match_catalog
from .capabilities import match_snapshot
from .class_review import approve_class, review_classes, revoke_class
from .core import adapt
from .documents import StaticBinding, load_yaml
from .inventory import InventoryError, Kubernetes, inventory_document
from .playbooks import build_reviews
from .placement import ROLES, validate_affinity, validate_selector
from .shared import SharedInventory


class _ManifestDumper(yaml.SafeDumper):
    def represent_str(self, value):
        return self.represent_scalar(
            "tag:yaml.org,2002:str", value, style="|" if "\n" in value else None
        )


_ManifestDumper.add_representer(str, _ManifestDumper.represent_str)


def _print_render(report, fmt):
    if fmt == "json":
        print(json.dumps(report, indent=2))
    else:
        if "manifest" in report:
            text = yaml.dump(report["manifest"], Dumper=_ManifestDumper, sort_keys=False)
            if load_yaml(text.encode()) != report["manifest"]:
                raise ValueError("Manifest YAML changed the reviewed object")
            print(text, end="")
        if report["compatibility"]["reasons"]:
            print(json.dumps(report["compatibility"], indent=2), file=sys.stderr)
    return 0 if "manifest" in report else 1


def _placement_args(parser):
    parser.add_argument(
        "--required-affinity",
        type=Path,
        action="append",
        default=[],
        metavar="FILE",
        help="Required node affinity YAML with nodeSelectorTerms for all roles",
    )
    parser.add_argument(
        "--role-affinity",
        action="append",
        default=[],
        metavar="ROLE:FILE",
        help="Required node affinity YAML for one role (once per role)",
    )
    parser.add_argument(
        "--node-selector",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Narrow the approved pool for all roles (repeatable)",
    )
    parser.add_argument(
        "--role-selector",
        action="append",
        default=[],
        metavar="ROLE:KEY=VALUE",
        help="Narrow aggregate, leader or worker placement (repeatable)",
    )


def _constraints(parser, args, enabled):
    if not enabled and (
        args.node_selector or args.role_selector or args.required_affinity or args.role_affinity
    ):
        parser.error("Placement options require a matching or rendering command")
    common, roles = {}, {}

    def append(target, term):
        key, sep, value = term.partition("=")
        if not sep or (key in target and target[key] != value):
            parser.error("Expected non-conflicting selector terms KEY=VALUE")
        try:
            target.update(validate_selector({key: value}))
        except ValueError as exc:
            parser.error(str(exc))

    for term in args.node_selector:
        append(common, term)
    for term in args.role_selector:
        role, sep, pair = term.partition(":")
        if not sep or role not in ROLES:
            parser.error("Expected role aggregate, leader or worker")
        append(roles.setdefault(role, {}), pair)

    def read_rule(path):
        try:
            return validate_affinity(load_yaml(path.read_bytes()))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))

    if len(args.required_affinity) > 1:
        parser.error("Specify --required-affinity only once")
    affinities = {}
    for term in args.role_affinity:
        role, sep, path = term.partition(":")
        if not sep or role not in ROLES or role in affinities:
            parser.error("Expected one ROLE:FILE per aggregate, leader or worker")
        affinities[role] = read_rule(Path(path))
    return dict(
        node_selector=common,
        role_selectors=roles,
        required_affinity=read_rule(args.required_affinity[0]) if args.required_affinity else None,
        role_affinities=affinities,
    )


def shared_cli(argv):
    parser = argparse.ArgumentParser(
        prog="adapter shared", description="Review and publish versioned ConfigMap bindings."
    )
    parser.add_argument(
        "action",
        choices=["review", "refresh", "apply", "catalog", "export", "match", "render", "serve"],
    )
    parser.add_argument(
        "--catalog", type=Path, help="Trusted Playbooks catalog for match, render or serve"
    )
    parser.add_argument("--project", help="Target project for binding lookup")
    parser.add_argument("--node-type", help="Published node type to review")
    parser.add_argument("--recipe", help="Exact Playbooks recipe ID")
    parser.add_argument(
        "--replay-ports", type=int, help="Reviewed legacy reference port count for this recipe only"
    )
    parser.add_argument("--port", type=int, help="Local review server port (default 8767)")
    parser.add_argument("--namespace")
    parser.add_argument("--kubeconfig", type=Path)
    parser.add_argument(
        "--capabilities",
        type=Path,
        help="Exported capabilities for offline match or match-only serve",
    )
    parser.add_argument(
        "--include-label",
        action="append",
        default=[],
        metavar="KEY",
        help="Additional placement label to export (repeatable)",
    )
    parser.add_argument("--client", choices=["oc", "kubectl"], default="oc")
    parser.add_argument(
        "--snapshot",
        type=Path,
        action="append",
        help="Replace the full private snapshot set (refresh only)",
    )
    parser.add_argument(
        "--revision",
        help="Required review revision for apply; optional binding decisionId for render/serve",
    )
    parser.add_argument(
        "--approve-dra-migration",
        action="store_true",
        help="Confirm the reviewed switch to or from composite DRA (apply only)",
    )
    parser.add_argument("--format", choices=["yaml", "json"], default="yaml")
    _placement_args(parser)
    parser.add_argument(
        "--placement-revision", help="Require the placementRevision returned by shared match"
    )
    args = parser.parse_args(argv)
    constraints = _constraints(parser, args, args.action in ("match", "render", "serve"))
    if args.capabilities:
        if args.action not in ("match", "serve") or args.kubeconfig or args.namespace:
            parser.error("--capabilities requires offline match or serve without cluster arguments")
        if (
            args.placement_revision
            or args.revision
            or args.recipe
            or args.node_type
            or args.replay_ports is not None
        ):
            parser.error("Offline snapshots are for matching only")
    elif not (args.kubeconfig and args.namespace):
        parser.error("Cluster operations require --namespace and --kubeconfig")
    if args.include_label and args.action != "export":
        parser.error("--include-label requires export")
    if args.placement_revision is not None and args.action not in ("render", "serve"):
        parser.error("--placement-revision requires render or serve")
    if args.snapshot and args.action != "refresh":
        parser.error("Only refresh accepts snapshots")
    if (args.action in ("match", "render", "serve")) != (args.catalog is not None):
        parser.error("--catalog is required for match, render and serve only")
    if args.action == "apply" and not args.revision:
        parser.error("apply requires --revision")
    if args.approve_dra_migration and args.action != "apply":
        parser.error("--approve-dra-migration requires apply")
    if args.port is not None and (args.action != "serve" or not 1 <= args.port <= 65535):
        parser.error("--port requires serve and a valid port")
    if args.action in ("render", "serve") and not args.capabilities:
        if not all((args.recipe, args.node_type, args.project)):
            parser.error("render and serve require --recipe, --node-type and --project")
    elif (
        args.recipe
        or args.node_type
        or args.replay_ports is not None
        or (args.revision and args.action != "apply")
        or (args.project and args.action not in ("match", "serve"))
    ):
        parser.error("Unexpected shared binding options")
    try:
        if not args.capabilities:
            service = SharedInventory(Kubernetes(args.kubeconfig, args.client), args.namespace)
        if args.capabilities:
            snapshot = load_yaml(args.capabilities.read_bytes())
            catalog = json.loads(args.catalog.read_bytes())
            report = match_snapshot(catalog, snapshot, project=args.project, **constraints)
            if args.action == "serve":
                from .server import serve

                serve(port=args.port or 8767, shared_matches=lambda: report)
                return 0
        elif args.action == "export":
            report = service.export_capabilities(include_labels=args.include_label)
        elif args.action == "refresh":
            snapshots = (
                [json.loads(p.read_bytes()) for p in args.snapshot] if args.snapshot else None
            )
            report = service.refresh(snapshots)
        elif args.action == "apply":
            report = service.apply(args.revision, approve_dra_migration=args.approve_dra_migration)
        elif args.action == "catalog":
            report = service.catalog()
        elif args.catalog:
            catalog = json.loads(args.catalog.read_bytes())

            def matches():
                return service.match(catalog, project=args.project, **constraints)

            def render():
                return service.render(
                    catalog,
                    recipe=args.recipe,
                    node_type=args.node_type,
                    project=args.project,
                    replay_ports=args.replay_ports,
                    expected_revision=args.revision,
                    expected_placement=args.placement_revision,
                    **constraints,
                )

            if args.action == "serve":
                from .server import serve

                serve(port=args.port or 8767, shared_matches=matches, shared_render=render)
                return 0
            if args.action == "render":
                return _print_render(render(), args.format)
            report = matches()
        else:
            report = service.review()
    except InventoryError as exc:
        parser.error(str(exc))
    except ValidationError as exc:
        parser.error(
            "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in exc.errors())
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
        parser.error("Invalid shared document, snapshot or provider response")
    print(
        json.dumps(report)
        if args.format == "json"
        else yaml.safe_dump(report, sort_keys=False).rstrip()
    )
    return 0


def classes_cli(argv):
    parser = argparse.ArgumentParser(
        prog="adapter classes", description="Review hardware classes without a recipe."
    )
    parser.add_argument("action", choices=["discover", "serve", "approve", "revoke", "match"])
    parser.add_argument(
        "--catalog", type=Path, help="Trusted Playbooks catalog.json for match or serve"
    )
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument("--client", choices=["oc", "kubectl"], default="oc")
    parser.add_argument("--snapshot", type=Path, action="append", default=[])
    parser.add_argument("--format", choices=["yaml", "json"], help="Output format (default: yaml)")
    parser.add_argument("--class-id", help="Candidate classId for approve or revoke")
    parser.add_argument("--revision", help="Exact reviewed class revision for approve")
    parser.add_argument("--form-factor", help="Confirmed GPU form factor, e.g. SXM or PCIE")
    parser.add_argument("--decision-id", help="Exact saved decisionId for revoke")
    parser.add_argument("--port", type=int, help="serve only (default: 8766)")
    _placement_args(parser)
    args = parser.parse_args(argv)
    constraints = _constraints(parser, args, args.action in ("match", "serve"))
    if any(constraints.values()) and not args.catalog:
        parser.error("Placement options require --catalog")
    if args.action == "match" and not args.catalog:
        parser.error("match requires --catalog")
    if args.catalog and args.action not in ("match", "serve"):
        parser.error("--catalog requires match or serve")
    if args.port is not None and (args.action != "serve" or not 1 <= args.port <= 65535):
        parser.error("--port requires serve and a port from 1 to 65535")
    if args.action == "serve" and args.format:
        parser.error("--format does not apply to serve")
    if args.action == "approve":
        if not all((args.class_id, args.revision, args.form_factor)) or args.decision_id:
            parser.error("approve requires --class-id, --revision and --form-factor")
    elif args.action == "revoke":
        if (
            not (args.class_id and args.decision_id)
            or args.snapshot
            or args.revision
            or args.form_factor
        ):
            parser.error(
                "revoke requires --class-id and --decision-id without snapshots or approval options"
            )
    elif any((args.class_id, args.decision_id, args.revision, args.form_factor)):
        parser.error("Decision options require approve or revoke")
    try:
        reader = Kubernetes(args.kubeconfig, args.client)
        store = ApprovalStore(args.kubeconfig)
        snapshots = [json.loads(path.read_bytes()) for path in args.snapshot]
        catalog = json.loads(args.catalog.read_bytes()) if args.catalog else None

        def evaluate():
            return review_classes(reader, store, snapshots)

        def matches():
            return match_catalog(catalog, reader, store, snapshots, **constraints)

        if args.action == "serve":
            from .server import serve

            serve(
                port=args.port or 8766, classes=evaluate, matches=matches if args.catalog else None
            )
            return 0
        if args.action == "match":
            report = matches()
        elif args.action == "approve":
            report = approve_class(
                reader,
                store,
                snapshots,
                class_id=args.class_id,
                revision=args.revision,
                form_factor=args.form_factor,
            )
        elif args.action == "revoke":
            report = revoke_class(store, class_id=args.class_id, decision_id=args.decision_id)
        else:
            report = evaluate()
    except InventoryError as exc:
        parser.error(str(exc))
    except OSError as exc:
        parser.error(f"File or server error: {exc.strerror}")
    except (ValueError, KeyError, TypeError, AttributeError):
        parser.error("Invalid hardware observation or Kubernetes response")
    if args.format == "json":
        print(json.dumps(report))
    else:
        print(yaml.safe_dump(report, sort_keys=False), end="")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "shared":
        return shared_cli(argv[1:])
    if argv and argv[0] == "classes":
        return classes_cli(argv[1:])
    if argv and argv[0] == "locality":
        from .locality import locality_cli

        return locality_cli(argv[1:])
    if argv and argv[0] == "discover":
        from .discovery import discover_cli

        return discover_cli(argv[1:])
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Discover hardware: adapter classes --help. Generate a binding: adapter discover --help. Inspect offline GPU–NIC paths: adapter locality --help.",
    )
    parser.add_argument(
        "command", choices=("check", "render", "preview", "inventory", "approve", "revoke", "serve")
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        help="Playbooks manifest, or built catalog.json for preview/serve",
    )
    parser.add_argument(
        "--profile",
        required=True,
        type=Path,
        action="append",
        help="Trusted site binding (repeatable for preview, serve or inventory)",
    )
    parser.add_argument("--kubeconfig", type=Path, help="Opt into live GET-only inventory checks")
    parser.add_argument("--client", choices=["oc", "kubectl"], default="oc")
    parser.add_argument("--revision", help="Already reviewed digest for noninteractive approve")
    parser.add_argument(
        "--approved-revision",
        action="append",
        default=[],
        help="Administrator-reviewed inventory digest",
    )
    parser.add_argument(
        "--rhaii-report",
        type=Path,
        help="Optional legacy report.json for inventory diagnostics only",
    )
    parser.add_argument("--port", type=int, help="Loopback port for serve (default 8765)")
    parser.add_argument(
        "--dashboard", type=Path, help="Serve a built Playbooks preview alongside the local API"
    )
    parser.add_argument(
        "--format",
        choices=("json", "yaml"),
        default="json",
        help="JSON review result (default) or just the rendered YAML",
    )
    _placement_args(parser)
    args = parser.parse_args(argv)
    constraints = _constraints(
        parser, args, args.command in ("check", "render", "preview", "serve")
    )
    if args.command != "render" and args.format == "yaml":
        parser.error("--format yaml is for render only")
    if args.command in ("check", "render", "approve", "revoke") and len(args.profile) != 1:
        parser.error(f"{args.command} requires exactly one --profile")
    if args.revision is not None and args.command != "approve":
        parser.error("--revision is for approve only")
    if args.rhaii_report and args.command != "inventory":
        parser.error("--rhaii-report is for inventory only")
    if args.command in ("inventory", "approve", "revoke"):
        if args.input or not args.kubeconfig or args.approved_revision:
            parser.error(
                f"{args.command} requires --kubeconfig and --profile, no input manifest or runtime pins"
            )
    elif not args.input or args.rhaii_report:
        parser.error("input is required; --rhaii-report is for inventory only")
    if args.approved_revision and not args.kubeconfig:
        parser.error("--approved-revision requires --kubeconfig")
    if args.port is not None and (args.command != "serve" or not 1 <= args.port <= 65535):
        parser.error("--port must be a valid TCP port for serve")
    if args.dashboard and args.command != "serve":
        parser.error("--dashboard is for serve only")
    reader = Kubernetes(args.kubeconfig, args.client) if args.kubeconfig else None
    store = ApprovalStore(args.kubeconfig) if args.kubeconfig else None
    try:
        profiles = [load_yaml(path.read_bytes()) for path in args.profile]
        if args.command == "approve":
            decision = review(reader, store, profiles[0], args.revision)
            if decision is None:
                print("No approval saved.", file=sys.stderr)
                return 1
            print(f"Approved {decision['revision']} locally. Reload the preview.")
            return 0
        if args.command == "revoke":
            binding = StaticBinding.model_validate(profiles[0])
            record = store.read(binding)
            if not record or record["state"] != "approved":
                print("No saved approval for this binding.", file=sys.stderr)
                return 1
            store.write(binding, record["revision"], "revoked")
            print(f"Revoked {record['revision']} locally. Reload the preview.")
            return 0
        if args.command == "inventory":
            report = json.loads(args.rhaii_report.read_bytes()) if args.rhaii_report else None
            document = inventory_document(reader, profiles, report)
            for pool, profile in zip(document["pools"], profiles):
                record = store.read(StaticBinding.model_validate(profile))
                pool["localApproval"] = record
                if (
                    record
                    and record["state"] == "approved"
                    and record["revision"] != pool["revision"]
                ):
                    pool["localApproval"]["state"] = "stale"
            print(json.dumps(document, indent=2))
            return 0
        if args.command in ("preview", "serve"):
            catalog = json.loads(args.input.read_bytes())

            def evaluate():
                return build_reviews(
                    catalog,
                    profiles,
                    reader=reader,
                    approved=args.approved_revision,
                    store=store,
                    **constraints,
                )

            if args.command == "serve":
                from .server import serve

                if (
                    args.dashboard
                    and (args.dashboard / "catalog.json").resolve() != args.input.resolve()
                ):
                    parser.error("serve must use the dashboard's own catalog.json")
                serve(evaluate, args.port or 8765, args.dashboard)
                return 0
            try:
                result = evaluate()
            except (KeyError, AttributeError, IndexError) as exc:
                raise ValueError("Malformed catalog entry") from exc
            print(json.dumps(result, indent=2))
            return 0
        pins = store.revisions(profiles[0], args.approved_revision) if store else ()
        result = adapt(
            args.input.read_bytes(), profiles[0], reader=reader, approved=pins, **constraints
        )
    except InventoryError as exc:
        print(f"Inventory unavailable: {exc}", file=sys.stderr)
        return 2
    except ValidationError as exc:
        fields = [f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in exc.errors()]
        print("Invalid profile: " + "; ".join(fields), file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"File or server error: {exc.strerror}", file=sys.stderr)
        return 2
    except (ValueError, TypeError, RecursionError):
        print(
            "Invalid document: check YAML, resource quantities and manifest structure.",
            file=sys.stderr,
        )
        return 2

    if args.command == "check":
        print(json.dumps(result["compatibility"], indent=2))
        return 0 if "manifest" in result else 1
    return _print_render(result, args.format)
