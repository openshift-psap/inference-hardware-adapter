# First-stage delivery plan

**Agreed priorities · 18 December 2026.** The first stage is an operator
workflow: discover once, approve hardware and mappings, then let consumers
review deployments using those approvals. The [architecture map](architecture-map.md)
tracks implementation. The [working notes](research/README.md) track evidence.
These priorities span several [design phases](distributed-inference-inventory.md#delivery-phases).

## P0 · Required work

For the selected model, suggest recipes by approved hardware capability
and placement. Defer SLO-based filtering and ranking until the catalog
has enough comparable recipes. This does not change ConfigIQ custom sizing.

**20 December addition · [Placement boundary](hardware-inventory-contract.md#placement-boundary).**
Before ConfigIQ or dashboard integration, intersect recipe and caller selectors
and required node affinity with each approved class independently. Verify
AND/OR composition, overlapping branches, per-role capacity, distinct PP2
workers, conflicts, incomplete reads and stale placement reviews. Never expand
an approved selector or silently drop a user's constraints.

| # | Deliverable | Acceptance check |
|---|---|---|
| 1 | Shared inventory persistence | A second authorized operator can retrieve the same approved revision after restart. Keep private node evidence separate from consumer data. Retain local mode. |
| 2 | Reusable mapping approval | Review accelerator resource, per-role RDMA units, port coverage, ownership, fabric and project NAD references independently of the recipe. Reject conflicting resource writers. |
| 3 | Publish the consumer catalog | A restricted caller receives only approved node types and exact selectors. No Node list access, raw snapshots or administrator decisions in the consumer response. |
| 4 | Invalidate on refresh | Replace a node, change a driver snapshot or edit a NAD. Suppress affected entries and reject stale reviews; timestamp-only refreshes retain approval. No continuous watcher required. |
| 5 | Verify restricted access | On Janus prove the launcher, tokenless collector, reviewer and consumer permissions separately, including expected denials. See [permissions](permissions.md). |
| 6 | Existing composite target | Keep `composite.dra.io/gpu-nic-pair` on a verified target. Check actual allocation, both endpoints and NADs; do not also request component devices. Continue supporting the whole-node shared path. |
| 7 | Repository checkpoint | Inspect and test each worktree, separate adapter and RHAII changes from concurrent demo work, exclude private evidence and build outputs, and record exact revisions. RHAII checkpoints stay local pending explicit approval per PR. |

**Storage decision:** use [versioned ConfigMap documents](shared-inventory.md)
for the first release. Separate staged admin edits from generated inventory
and published selectors. The initial standard GPU and uniform shared-RoCE
flow is tested offline. Live role qualification, per-role overrides and
composite target support remain open.

## P1 · Qualification and integration

| # | Work | Completion evidence |
|---|---|---|
| 8 | Bare-metal comparison | Deferred until access is confirmed. Follow the [comparison plan](distributed-inference-inventory.md#bare-metal-replay-plan). |
| 9 | Per-port SR-IOV | Qualify [partial-node layouts](hardware-inventory-contract.md#partial-node-prefill-and-decode), including eight distinct PFs, eight VFs per PF and concurrent TP1/TP2 demand. |
| 10 | Negative cases | Exercise mixed hardware, selector leakage, stale approvals, partial publication, overlapping allocators and missing resources. Verify unaffected classes remain available. |
| 11 | [Recipes in ConfigIQ](#11-recipes-in-configiq) | Exercise both recipe review and independent sizing with a restricted user. |
| 12 | [Janus installation rehearsal](#12-janus-installation-rehearsal) | A second operator can reproduce installation, verification and cleanup from pinned artifacts on Janus. |
| 13 | [RHAII upstream preparation](research/rhaii-upstream-plan.md) | Reviewable changes, reproducible tests, sanitized evidence and an explicit maintainer decision on packaging. |

## 11. Recipes in ConfigIQ

**Agreed navigation:** add **Recipes** as a left-navigation item in the
existing **ConfigIQ plugin**. Inference Playbooks remains the recipe source.
The current standalone preview is a development aid, not a second plugin.
The administrator inventory UI remains separate and deferred.

Design reference: Yuchen’s *Size and deploy — combined*, local file
`configiq-recipe-ui-mockup-v1.4.html` (SHA-256
`98c1418bda2485eb691878250fe782975b147f55351937b901ef2ca87eb21aa9`).
The mockup illustrates the combined experience; the navigation agreement
defines where users enter it. See also [ConfigIQ design PR #396](https://github.com/redhat-performance/configiq/pull/396).

| User action | Minimum integration |
|---|---|
| Open Recipes | Browse by model and approved hardware class. Rank exact RHOAI versions first; show older minor versions with the warning. Keep missing evidence visible. |
| Inspect a recipe | Show benchmark runs and provenance, configuration, serving arguments, manifest and notes. Label measured vs simulated data. Say “measured on this cluster” only with matching run provenance. |
| Quick Deploy | Preserve the pinned recipe. Show adapted YAML, changes and blockers. Only a supported binding can proceed to dashboard dry-run, confirmation and submission as the signed-in caller. |
| Customize or no recipe | Pass model and explicit intent only. ConfigIQ collects workload and SLOs, runs sizing and shows the AISimulate frontier. Keep export-only candidates distinct. Allow return to the recipe. |
| No mapping or stale revision | Explain the missing administrator action or refresh the review. Never silently resize a model to fix a binding error. |

Use a project-authorized backend projection, not the local administrator
API or private snapshots in the browser. The adapter owns matching and
binding, the dashboard owns submission, and native RHOAI owns lifecycle.
The local plugin uses `/configiq/recipes` with a separate read-only Alpha 5
service. The dashboard proxy and creation path still require a live
restricted-user rehearsal. See [working notes](research/README.md#current-handoff).

## 12. Janus installation rehearsal

**Use Janus.** Keep the L4 lab out of this exercise. The [Helm lifecycle
smoke test](research/janus-helm.md) passed with synthetic data on a CPU worker.
During the benchmark, limit tests to non-GPU workers and do not allocate
GPUs, RDMA devices or secondary interfaces. Run the full rehearsal separately.

1. Pin the [Helm chart](../deploy/README.md), site values, adapter, collector
   and catalog revisions and image digests. Start with a clean checkout and local configuration directory.
   Record prerequisites, existing namespaces and resources, and which
   identity performs each step.
2. Follow [packaged collection](discovery.md#packaged-collection) using an
   isolated test namespace and the [launcher Role](../deploy/collector/role.yaml).
   Confirm policy admission, image pull, no API token in the pod and no
   GPU/RDMA requests. Verify the launcher cannot exec into pods.
3. Compare [class discovery](classes.md) with and without snapshots.
   Review an explicit test revision, publish it to the isolated test scope
   once P0 is available, then read it as a restricted consumer.
4. Screen the pinned catalog, verify the older-version warning, inspect a
   single-node review and a blocked multi-node mapping. Demonstrate that
   revocation removes the selection. A serving launch is a separate test.
5. Rehearse upgrade and rollback with a pending draft. Verify all three
   inventory ConfigMaps retain their exact data. Launch a manual refresh
   from the optional suspended template and confirm the draft survives.
6. Repeat from the instructions as a second operator. Capture versions,
   effective privileges, outcomes and deviations. Remove only test-owned
   resources; verify existing attachments, caches and workloads are intact.

The deliverable is a versioned operator runbook, including rollback and
troubleshooting, plus a sanitized Janus rehearsal record.
