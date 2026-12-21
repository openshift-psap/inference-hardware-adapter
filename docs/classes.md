# Discover hardware classes before choosing a recipe

`adapter classes discover` reads Kubernetes objects and optionally joins
saved RHAII snapshots. It needs no recipe, project, approval or running
collector. The output is a **review-only** `HardwareClassCandidates` report,
not a deployment binding or published catalog.

```sh
uv run adapter classes discover --kubeconfig "$KUBECONFIG"

# Enrich the report with existing snapshots, one per observed node.
uv run adapter classes discover --kubeconfig "$KUBECONFIG" \
  --snapshot build/private-run-01/node-0.json \
  --snapshot build/private-run-01/node-1.json
```

YAML is the default; use `--format json` for automation. Use `--client kubectl`
instead of `oc` if needed. [Permissions](permissions.md#adapter-and-playbooks-preview)
are read-only. `providerErrors` distinguishes failed optional reads from
successful reads with no matching offers. A failed Node list aborts discovery.

## Class review API

The CLI and local HTTP endpoint share `review_classes`, which wraps
`discover_classes` with local approval status.
The endpoint is for an administrator inspecting candidates, not a published
catalog of approved classes for Playbooks or ConfigIQ.

```sh
uv run adapter classes serve --kubeconfig "$KUBECONFIG" --port 8766
# In a second terminal:
curl -fsS http://127.0.0.1:8766/v1/classes
```

Optionally pass the same repeated `--snapshot` arguments as `discover`.
Snapshots are loaded once at startup; restart after replacing them. Each
GET refreshes Kubernetes observations. The operator fixes the kubeconfig,
client and files at launch. There are no query parameters or mutation
routes. This loopback server is separate from the Playbooks preview.
For a future browser UI, serve assets and API under the same origin.

Embedded callers can use Python directly:

```python
from pathlib import Path
from inference_hardware_adapter import ApprovalStore, Kubernetes, review_classes

reader = Kubernetes(Path.home() / ".kube" / "config")
report = review_classes(reader, ApprovalStore(reader.kubeconfig), snapshots=[])
```

### What the UI should display

| Response | Interpretation |
|---|---|
| `200`, `HardwareClassCandidates`, `reviewOnly: true` | Same document as `classes discover --format json`. Select rows by `classId`, not array position. Invalidate pending review when `revision` changes or the class disappears. |
| `200`, `providerErrors` not empty | Incomplete provider coverage. Show the missing providers alongside remaining observations. |
| `200`, empty `classes` | Show `skipped` counts and any provider errors. Do not imply that the cluster is empty. |
| `400` / `403` | Unexpected parameters, disallowed origin or denied inventory access. |
| `422` / `503` | Invalid inputs or unavailable inventory. Clear stale review actions. |

Render `hardware`, `allocations`, `nodeFloor` and `review` separately.
Review strings are machine codes. Use display labels in the UI and preserve
unknown codes. A null value means unknown, not zero. Treat `classId` and
`revision` as opaque. Display `approvalBlockers` separately from `review`
items. Only `localApproval.state: approved` describes a current local hardware
decision. Do not use the form factor from a stale or revoked decision.

## Local hardware approval

Approve the observed GPU hardware class once for reuse across recipes.
This records a form factor declaration and pins the exact reviewed revision.
It does **not** approve allocation strategies, reachability, ownership, project
attachments or a serving manifest. Those require separate binding checks.
`reviewOnly: true` still applies to the candidate report.

1. Run `classes discover` with the saved snapshots. Inspect the selected
   `classId`, `revision`, `hardware`, `allocations`, `review` and any provider
   errors. Verify the form factor independently when the product label is generic.
2. Supply the same snapshot set and the two reviewed identifiers below. Use
   the actual verified form factor (`SXM`, numbered SXM generation or `PCIE`).
3. Refresh discovery or `GET /v1/classes`. Keep the returned `decisionId`
   for revocation even if the class later disappears.

```sh
uv run adapter classes approve --kubeconfig "$KUBECONFIG" \
  --snapshot build/private-run-01/node-0.json \
  --snapshot build/private-run-01/node-1.json \
  --class-id "$CLASS_ID" --revision "$REVISION" --form-factor "$FORM_FACTOR"

# Revoke the specific saved decision without needing a live cluster.
uv run adapter classes revoke --kubeconfig "$KUBECONFIG" \
  --class-id "$CLASS_ID" --decision-id "$DECISION_ID"
```

`approve_class` recomputes the candidate before writing. Missing peer topology,
an unsafe selector, unready members, no verified GPU offer or a contradictory
form factor prevent approval. The same approval is idempotent; revoke before
changing a declaration on an unchanged revision. `revoke_class` rejects a
superseded decision ID. The HTTP service has no approval write route.

Decisions are private local files under
`$XDG_CONFIG_HOME/inference-hardware-adapter/approvals/classes/` (default
`~/.config/...`), scoped by resolved kubeconfig path and class ID. They
include a timestamp and local operator UID. Discovery reports `unreviewed`,
`approved`, `stale` (same class, different revision), or `revoked`. A changed
shape gets a new ID. Review again after changes and refresh saved snapshots;
there is no background watcher. Active scheduling taints affect the revision.

## Catalog-wide matching

Use the same kubeconfig and snapshot files as the approval. The operator
selects a trusted local Playbooks export. No project or binding is required.

```sh
uv run adapter classes match --kubeconfig "$KUBECONFIG" \
  --catalog "$PLAYBOOKS/.build/site/catalog.json" \
  --snapshot build/private-run-01/node-0.json \
  --snapshot build/private-run-01/node-1.json
```

Output defaults to YAML. `--format json`, Python
`match_catalog(catalog, reader, store, snapshots)` and `GET /v1/classes/matches`
return the same `CatalogHardwareMatches` report. To enable the endpoint
use `classes serve` in place of `classes match` above. The server reads
the catalog and snapshots at startup and refreshes inventory and approval
state once per request. Restart to change files. Without `--catalog` the
endpoint is absent. Browser-supplied paths and query arguments are rejected.

Check `approvalState` first. Only current, approved classes without blockers
have `entries` and `counts`. A missing result list is **not** a catalog with
zero matches. Discard cached results if a class disappears, a refresh fails,
or the catalog digest, class revision, decision ID or observed RHOAI release changes.

Use `suggestedEntryIds` for the ranked shortlist. Show matching major/minor
versions first, followed by older minor versions of the same major with an
`older_rhoai_recipe` warning naming both releases. Within a tier retain catalog
order. Only `compatible` and `compatible_with_warnings` qualify. Older entries
with blockers remain visible under `entries` with both the warning and reasons.

The matcher reads the preferred DataScienceCluster API version and checks
`status.release.version` on a single Ready OpenShift AI installation. Compare
major/minor numerically; ignore patch differences. Newer targets, different
majors and unverified installations are not suggested. A denied lookup is
`unknown`, not `absent`. The platform lookup does not change hardware approval.

- `hardwareDecision` evaluates the reference hardware profile independently
  of runtime version. It does not certify a particular artifact or pod layout.
- `platformStatus` is `exact`, `older`, `unverified`, `unknown` or
  `independent` (for example, standalone vLLM).
- `decision` combines that evidence with supported artifact and placement
  checks. Display `reasons` even on a suggested entry.

| Decision | Meaning for the administrator |
|---|---|
| `compatible` | Hardware fits the supported reference and role requests. Continue to binding review. |
| `compatible_with_warnings` | Inspect advisories, for example current scheduling taints. This is not a scheduling guarantee. |
| `indeterminate` | Check missing or invalid input evidence. Multi-node entries always need a separate project network binding. |
| `incompatible` | Known mismatch, such as a GPU model difference or insufficient node capacity. |
| `unsupported` | Entry is blocked or outside adapter scope, such as a standalone vLLM artifact or unimplemented parallelism. |

Each result retains the Playbooks entry ID, four-part identity and structured
reasons. Duplicate identities or IDs reject the catalog. A broken digest on
one supported entry prevents its match without dropping other recipes.
The first round screens whole-node TP and PP2 × TP RHOAI layouts.
It checks model, form factor, GPU count, NVLink domains, architecture, host
memory minimum, per-role requests and available network observations.
No aggregate bandwidth substitution or legacy replay override is inferred.
The report contains no manifest. Cross-version suggestions do not rewrite
or qualify an older artifact. The [recipe-specific discovery](discovery.md)
and preview paths still target the pinned RHOAI 3.6 examples. Use them
for allocation, NAD, fabric and ownership review before rendering.

To use a **published** mapping instead of a local hardware-only decision,
use [shared match and render](shared-inventory.md#resolve-an-approved-binding-for-a-recipe)
with the intended workload project.

## What a candidate means

- The starting population is NVIDIA product-labelled nodes. `skipped` counts
  nodes with missing counts or unconfirmed dedicated GPU use. No MIG, MPS
  or time-sharing capacity is added to a whole-GPU class.
- Each class groups equal GPU and host shapes. A generic
  product label leaves form factor unknown. Without snapshots, NVLink and
  RDMA observations are unknown, not zero. Partial snapshot coverage can
  split a group. Duplicate and nonmember Node UIDs are rejected.
- `classId` excludes RDMA ports and allocation offers. For standard GPUs,
  `revision` pins membership, readiness, taints, capacity, GPU identities,
  peer topology, collector provenance, kernel and GPU driver evidence.
  Composite-only classes also pin pair evidence. A new capture time alone
  does not change the revision. Network offers can change without a new
  GPU revision: refresh the report before using them.
- Only common offers are reported. For shared resources, use the smallest
  allocatable count across workers. `mixed_rdma_ports` means the class
  has no uniform port summary; an approved mapping checks its participating
  slots on every worker. See [Alpha 5 migration](shared-inventory.md#upgrading-from-alpha-5).
- `nodeFloor` is the minimum allocatable CPU and memory among members.
  `readyNodes` does not imply free GPUs or matching tolerations. A selector
  is withheld if it would include any node outside the candidate, including
  a skipped node. No labels are written.
- Review prompts identify missing evidence. Similar nodes need not be on
  the same fabric. Confirm form factor, fabric membership, connectivity,
  attachments, competing allocators and resource ownership before use.

## Allocation alternatives per node

| Offer | Required evidence | Limit |
|---|---|---|
| `devicePlugin` | `nvidia.com/gpu` allocatable equals the dedicated GPU count | A GPU unit is not a NIC. |
| `shared` | Standard GPU path and positive units matching a ready NICClusterPolicy shared plugin | Whole-node only. Units are not physical ports or per-pod requests. |
| `sriov` | Synchronized SriovNetworkNodeState, distinct PF addresses, RDMA netdevice VF ranges and unique allocatable resource keys | `allPfPodCapacity` is the smallest VF supply across the observed PFs assuming one VF per PF per pod. Verify physical port mapping and NADs separately. Aggregate keys do not qualify. |
| `composite` | Complete latest node-local `composite.dra.io` ResourceSlice generations with distinct `gpu-nic-pair` components | `endpointMatch` checks GPU and active Ethernet NIC PCI addresses against snapshots. Shared roots are reported separately. Verify the actual `composite.dra.io/gpu-nic-pair` allocation path before deployment. |

Do not sum these offers. The same GPU or NIC may appear through several
providers. This round does not configure independent DRA claims. Continue
to use [recipe discovery](discovery.md) and [binding review](inventory.md)
for supported deployments. See [Janus evidence](research/r5-janus-live.md#recipe-independent-class-discovery)
and the [classification design](research/r7-hardware-classification.md).
