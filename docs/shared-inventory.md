# Shared inventory: stage, review, apply

The first release uses **three ordinary, namespaced ConfigMaps**. The
documents inside `data` use `hardware.inference.openshift.io/v1alpha1`.
No CRD or controller is required. Local file mode remains independent.

| ConfigMap | Document | Who writes it |
|---|---|---|
| `iha-inventory` | `inventory.yaml` · `HardwareInventory` | Publisher: private snapshots, last applied bindings, approval times, revisions and withheld status |
| `iha-staged` | `bindings.yaml` · `HardwareBinding` | Administrator: desired bindings, including work in progress |
| `iha-catalog` | `catalog.yaml` · `NodeTypeCatalog` | Publisher: approved names, selectors, optional infrastructure metadata and publication revision |

**Refresh never reads or writes the staged document.** Even a half-finished
or malformed draft cannot become active during a refresh. A previous approval
is evaluated using its own saved settings. Editing the live generated
ConfigMaps is not a supported customization path.

## Operator workflow

Use the [enablement guide](enablement.md) to decide which GPU and network
facts to verify and which fields belong in each binding.

Use the [versioned Helm chart](../deploy/README.md) in a dedicated namespace
with restricted access to private hardware data. Set `$NS` to the release
namespace. The chart seeds the three documents on first installation only;
ordinary upgrades and rollbacks never manage their contents.
Grant separate [inventory read permissions](permissions.md#shared-inventory)
to reviewers and publishers. The [raw Roles](../deploy/shared/roles.yaml)
and [empty ConfigMaps](../deploy/shared/configmaps.yaml) are installation
alternatives, not steps to repeat after Helm.

```sh
shared() { uv run adapter shared "$@" --namespace "$NS" --kubeconfig "$KUBECONFIG"; }
shared refresh --snapshot private/node-0.json --snapshot private/node-1.json
shared review
```

Copy the desired `classId` from the report. To stage a change:

```sh
oc --kubeconfig "$KUBECONFIG" -n "$NS" edit configmap iha-staged
```

Edit only `data.bindings.yaml`. For a standard GPU class, specify the
class ID, a stable, administrator-chosen name and independently verified
form factor. Add `sharedRoce` only for whole-node shared RDMA. The example
below is illustrative: confirm every declaration for the actual site.

```yaml
data:
  bindings.yaml: |
    apiVersion: hardware.inference.openshift.io/v1alpha1
    kind: HardwareBinding
    bindings:
      - name: h200-roce
        classId: "sha256:<copy the full digest from review>"
        formFactor: SXM
        sharedRoce:
          project: inference
          fabricGroup: fabric-a
          resource: nvidia.com/roce
          unitsPerPod: 1
          nads:
            - rail-a
            - rail-b
          allToAll: true
```

`bindings` is the **complete desired set**, not a patch. A name or class
may occur only once. Removing a row stages withdrawal; an empty list
withdraws everything only after review and apply. NAD order determines
interface order. The initial mapping assumes a uniform per-pod allocation.
Per-role overrides and SR-IOV publication are follow-up work.

For [whole-node shared RoCE](hardware-inventory-contract.md#shared-rdma-versus-sr-iov),
`exclusivePorts` is optional. Omission or `false` produces a review warning,
not a publication blocker. Each pod consumes the full dedicated GPU pool;
other NIC consumers are the site’s responsibility. `true` records additional
site assurance. Never set it just to silence a warning. Use matching CLI and
refresh image versions: the original `316f939` build still requires `true`.

```sh
shared review
# Read previous/proposed values, actions and blockers. Copy the top-level revision.
shared apply --revision 'sha256:<review digest>'
shared catalog
shared match --catalog "$PLAYBOOKS/.build/site/catalog.json" --project inference
```

`review` does not write. Actions are `add`, `edit`, `remove`, `revalidate`,
`restore` or `unchanged`. `apply` recomputes the review and refuses a changed
digest or any blocked proposal. It never submits a serving workload. The
Python equivalent is `SharedInventory(Kubernetes(path), namespace)` with
`refresh`, `review`, `apply`, `catalog` and `match` methods.

`catalog` reads only the public projection. `match` is an administrator
operation: it rechecks the private decision and live evidence before
screening a Playbooks catalog. A class match does not authorize deployment.

## Selective approval

To keep GPU-only workloads independent, first apply a standard binding
without a network block. Add `sharedRoce` to the same entry and review it.
`retainsGpuApproval: true` means the existing GPU decision and approval
time will be retained. Applying a changed network mapping still requires
its own fresh review. The top-level review covers the complete staged set.

When network evidence drifts, `match` and `refresh` report `networkWithheld`
by name. The retained GPU decision remains usable for single-node workloads.
Exports omit the failed mapping and live rendering refuses to use it.
After refresh records the withdrawal, restoring the NAD alone does not
reactivate it: review and apply again. Re-export after publication changes.
An entry first approved with networking has no independent GPU consent;
it is withheld as a unit if its mapping fails. A GPU or membership change
invalidates both paths. No alternate network allocator is selected.

For an existing binding, switching to or from `compositeRoce` reports
`draMigration: true`, including when the same pool is renamed. Check every
affected project and allocator, then confirm the [cutover](enablement.md#plan-the-dra-cutover):

```sh
shared review
shared apply --revision "$REVIEW_REVISION" --approve-dra-migration
```

In Python use `service.apply(revision, approve_dra_migration=True)`.
Confirmation cannot override a stale review or blockers. A migration
does not inherit the prior GPU-only approval. An initial composite binding
still needs normal review and apply. Native templates remain planned.

## Upgrading from Alpha 5

Upgrade all private inventory readers, the publisher and the refresh job
together before applying new bindings. Alpha 5's strict readers cannot read
the optional `gpuApproval` and `networkWithheldReasons` fields. Back up
the three documents before the upgrade; a Helm rollback alone does not
restore their contents.

While the old evidence is intact, `shared review` accepts the original
pins and shows `replacementClassId` for legacy entries. Before changing
network providers, copy that ID into the staged entry, verify the pool and
apply the reviewed revision. `verifiedLegacyGpu` marks an exact match with
the old GPU-only decision. For local approvals use `classes approve` with
the new class ID and revision; revoke an old decision using its recorded
`localApproval.classId`. If the old evidence has already changed, review
the pool from scratch. IHA never infers equivalence from the name alone.

## Driver-managed composite RoCE

This is a lab integration, not a product-supported RHOAI or OpenShift
allocation path. Approving it in IHA records a site decision only.

In alpha 4, select `compositeRoce` **instead of**
`sharedRoce` on the binding. Upgrade readers and the refresh image before
using this field; installed alpha 3 readers do not recognize it.

```yaml
compositeRoce:
  project: kimi-k3
  fabricGroup: janus-roce
  allToAll: true
```

Approval means the administrator has confirmed that the target project
supports `composite.dra.io/gpu-nic-pair` and that the installed driver
owns preparation. The adapter verifies complete pair offers and distinct
GPU and active Ethernet NIC endpoints against node snapshots. It does not
need to list NADs for this strategy. The adapter cannot prove successful
driver preparation from offers alone.

For an eight-GPU TP stage, the only device resource in each main container
is the pair key. CPU and memory remain as specified by the source:

```yaml
resources:
  requests:
    composite.dra.io/gpu-nic-pair: "8"
  limits:
    composite.dra.io/gpu-nic-pair: "8"
```

The limit mirrors the request; it is not a second allocation. The adapter
does not add component resources, claim references or a Multus annotation.
Conflicting writers, missing pairs or a different project withhold rendering.
See the [Janus in-memory replay](research/janus-helm.md#composite-target-replay)
and the [live one-, two- and eight-pair tests](research/janus-composite.md#multi-pair-results).

## Export capabilities for offline matching

Run the export once with reviewer access to the inventory namespace.
The `shared` helper above supplies cluster arguments. Use `adapter shared`
directly for offline commands so no credentials or namespace are passed.

```sh
umask 077
shared export --include-label topology.kubernetes.io/zone > capabilities.yaml

CATALOG="$PLAYBOOKS/.build/site/catalog.json"
adapter shared match --capabilities capabilities.yaml \
  --catalog "$CATALOG" --project kimi-k3
adapter shared serve --capabilities capabilities.yaml \
  --catalog "$CATALOG" --project kimi-k3
```

YAML is the default; `--format json` also works. In Python, call
`service.export_capabilities(include_labels=["topology.kubernetes.io/zone"])`
and pass the resulting dictionary to `match_snapshot(catalog, snapshot, project="kimi-k3")`.
Offline `serve` exposes only `GET /v1/shared/matches`. It loads its inputs
at startup. No Kubernetes client or cluster connection is required.

`HardwareCapabilitySnapshot` captures verified published classes, hardware
shape, per-member CPU and memory, approved project and network mode, port
rates, placement evidence, platform version and review pins. It excludes
drafts, withheld classes, raw node and device IDs, NAD names and credentials.
Members use hashed UID tokens. It contains no free GPU count or running jobs.
The private collector files used by `refresh --snapshot` are a different format.

Selector keys are included automatically. Repeat `--include-label KEY` for
other site-approved placement keys. Their values appear in the file, including
distinct combinations outside approved classes for partial-overlap detection.
Hostname export is rejected. An uncaptured key yields `selector_unresolved`,
even with `DoesNotExist` or `NotIn`. Only a captured key can prove absence.

Use a trusted export: `snapshotRevision` detects accidental changes, not
authorship. Check `capturedAt` and re-export after hardware, publication,
placement or platform changes. Use live `render` with the selected
`decisionId` and any `placementRevision` to revalidate before deployment.

## Resolve an approved binding for a recipe

Use the [administrator-selected strategy](hardware-inventory-contract.md#administrator-defined-strategy-selection)
from the live publication. The CLI, library and HTTP handlers recheck the
private applied record, public selector, class evidence and referenced NADs.
They never read `iha-staged` or choose another allocation provider.

```sh
CATALOG="$PLAYBOOKS/.build/site/catalog.json"
shared match --catalog "$CATALOG" --project kimi-k3 --format json

# For a complete recipe, no legacy override is needed.
shared render --catalog "$CATALOG" --project kimi-k3 \
  --node-type h200-8-roce --recipe glm-5.3-flash-h200-x8-mtp3
```

`--namespace` in the `shared` shell function selects the inventory store.
`--project` selects the target workload namespace. Without `--project`,
`match` remains a general screen and cannot resolve a distributed binding.
For RoCE, the project must match the applied strategy's `project`. In
shared mode the approved resource quantity and ordered NADs are reused for both roles,
and participating rates come from the lowest observed rate per approved
PCI mapping. A single-node recipe uses the standard GPU resource without
adding network requests or attachments.

Pass `--revision` with the selected class's `decisionId` from `shared match`
to reject a changed binding between selection and review. This is different
from the top-level digest that approves staged edits via `shared apply`.
Rendering currently requires an exact RHOAI 3.6 target and one supported,
digest-verified artifact. Older suggestions are not automatically rewritten.

### Narrow placement

Repeat `--node-selector KEY=VALUE` for common constraints and
`--role-selector ROLE:KEY=VALUE` for `aggregate`, `leader` or `worker`.
Use the same terms at match and render time. For example:

```sh
shared match --catalog "$CATALOG" --project kimi-k3 \
  --node-selector topology.kubernetes.io/zone=eu-de-2 --format json

shared render --catalog "$CATALOG" --project kimi-k3 \
  --node-type h200-8-roce --recipe glm-5.3-flash-h200-x8-mtp3 \
  --node-selector topology.kubernetes.io/zone=eu-de-2 \
  --revision "$DECISION_ID" --placement-revision "$PLACEMENT_REVISION"
```

For a pipeline, separate terms such as `--role-selector leader:rack=a`
and `--role-selector worker:rack=b` apply to the respective pod templates.
A missing role is unsupported, not silently ignored. Only use labels verified
at the site. Explicit equality terms from project policy can be supplied by
the caller; namespace admission defaults are not automatically discovered.

For `In`, `NotIn`, `Exists`, `DoesNotExist`, `Gt`, `Lt` or OR, pass
`--required-affinity FILE` for all roles and/or `--role-affinity ROLE:FILE`
once per role. Each file contains the value of Kubernetes
`requiredDuringSchedulingIgnoredDuringExecution`. For example, `zones.yaml`:

```yaml
nodeSelectorTerms:
  - matchExpressions:
      - key: topology.kubernetes.io/zone
        operator: In
        values: [zone-a, zone-b]
      - key: example.com/maintenance
        operator: DoesNotExist
  - matchExpressions:
      - key: example.com/rack
        operator: In
        values: [rack-c]
      - key: example.com/generation
        operator: Gt
        values: ["2"]
```

This selects nodes in zone A or B without the maintenance label, **or**
nodes in rack C with generation above 2. Both branches stay inside the
approved pool. Put a constraint shared by every branch in `--node-selector`
or include it in every term. Quote numeric values as strings.

```sh
shared match --catalog "$CATALOG" --project kimi-k3 \
  --required-affinity zones.yaml --role-affinity worker:worker.yaml
```

Repeat the flags for render. Python callers pass the parsed `zones.yaml`
as `required_affinity` and a role-to-rule map as `role_affinities`.
The resolver ANDs these with recipe affinity and equality selectors.
The limit is 256 combined terms per role, before removing empty branches.
Preferred affinity, pod affinity, `matchFields` and P/D rendering are unsupported.

`SharedInventory.match`, `SharedInventory.render`, `match_catalog`, `adapt`
and `build_reviews` accept `node_selector` and `role_selectors` dictionaries.
For live constraints that need membership resolution, each entry's `placement`
reports the effective selectors, eligible counts, membership digests and
resource floors. Pass its `placementRevision` to `render` as `expected_placement`
or `--placement-revision`. A mismatch blocks rendering even if the same
number of nodes still qualify. This pin is separate from the class decision.
No extra pin is needed when all terms are already part of the approved selector.
The local HTTP server takes placement arguments at startup only.

Offline review can prove a direct conflict or accept a selector already
implied by the pool. Additional terms require live evidence. See the
[placement boundary](hardware-inventory-contract.md#placement-boundary).

### Reviewed legacy Kimi-K3 replay

The published binding cannot supply missing **source** requirements. The
unmodified Kimi-K3 export lacks port count and speed, so normal review
withholds YAML. Only for the separately reviewed Phase 0 reference, use:

```sh
shared render --catalog "$CATALOG" --project kimi-k3 \
  --node-type h200-8-roce --recipe kimi-k3-vllm-h200-pp2-tp8 \
  --revision "$DECISION_ID" --replay-ports 8
```

This records a manual reference count, not a different target strategy.
A conflict with the published count or reference is blocking. Missing
reference speed remains a warning. Default output is round-trip checked
manifest YAML with advisories on stderr. `--format json` returns the
review object, input digests, strategy, manifest digest and change list.
Exit status 1 means no manifest passed review; 2 indicates an input or
inventory error. No workload is submitted.

### Python and local HTTP

`SharedInventory.match(catalog, project=...)` and
`SharedInventory.render(catalog, recipe=..., node_type=..., project=...,
expected_revision=..., replay_ports=...)` use the same resolver. To serve
the two JSON results locally, replace `render` with `serve` above:

- `GET /v1/shared/matches` screens the catalog without a replay override.
- `GET /v1/shared/render` reviews only the operator-selected recipe and
  can use its explicit replay setting.

The server binds to `127.0.0.1:8767` by default. The catalog is fixed at
startup; each request checks current approvals and evidence. Query overrides
are rejected. Check for a manifest even on HTTP 200; a stale or missing
binding returns HTTP 409. See [Janus results](research/janus-helm.md#project-specific-binding-review).

## Optional infrastructure metadata

Discovery reports `infrastructure` and private `infrastructureEvidence` on
each candidate. By default, publication retains the original selector-only
format and existing approvals. To opt in, add `infrastructure` to the
corresponding `bindings[]` item alongside `classId` and `formFactor`:

```yaml
infrastructure:
  provider: ibmcloud
```

Review and apply that edit. The provider must agree with discovery. An
example of the resulting **catalog entry** for Janus is:

```yaml
name: h200-8-roce
infrastructure:
  provider: ibmcloud
  instanceType: gx3d-160x1792x8h200
  virtualization: virtual-machine
nodeSelector:
  nvidia.com/gpu.product: NVIDIA-H200
  nvidia.com/gpu.count: "8"
  node.kubernetes.io/instance-type: gx3d-160x1792x8h200
```

`instanceType` comes from the existing selector when present. `guest` and
`physical-host` snapshots supply `virtual-machine` and `physical-host`,
respectively. Missing values are omitted. Node provider schemes and the
optional OpenShift platform are normalized to `ibmcloud`, `aws`, `azure`,
`gcp`, `openstack`, `vsphere` or `baremetal`. The adapter does not guess
the provider from the SKU. Unknown or conflicting providers prevent only
the opted-in mapping from being published. If the provider later changes,
refresh withholds the mapping for review.

Upgrade the publisher, refresh image and strict readers before opting in.
Alpha 2 rejects unknown fields. No additional labels or scheduling rules
are introduced, and a cloud difference alone never rejects a recipe.

## What happens on refresh?

| Situation | Result |
|---|---|
| Draft edited, renamed, deleted or syntactically invalid | Draft and comments stay byte-for-byte intact. The previously applied configuration is used. |
| Only observation timestamps changed | Existing approval and publication revision survive. |
| Node replaced or GPU driver changed | Withhold affected bindings and keep the applied settings for review. |
| Network mapping changed | Withhold that mapping. Keep a separately approved GPU path when its evidence still matches. |
| Original hardware returns | A withheld decision stays inactive until explicitly reviewed and applied again. |
| Class ID changed | Review shows `class_missing` and current candidates. Keep the friendly name, select the new ID manually, verify the mapping, then review and apply. |
| Concurrent writer | Kubernetes `resourceVersion` rejects a conflicting replace. Fetch the current state and repeat review. |

`shared refresh` without files reuses stored snapshots and rechecks Kubernetes
resources. To detect driver or device changes, pass the **complete** fresh
snapshot set with repeated `--snapshot`. There is no watcher. A consumer
reading only the catalog sees the last publication, not a live check.

Publication spans two objects, so it is not transactional. The publisher
withdraws changed entries before updating inventory and adds new entries
last. A failed refresh of the inventory source attempts to withdraw all
entries. A failed write or inaccessible API requires operator attention:
inspect both objects and rerun refresh before trusting publication. Keep a
single publisher per namespace. A ConfigMap has a 1 MiB data limit; oversized
documents are rejected before writing. Do not store credentials or raw logs.

## Tracked follow-up: hardware replacement

Preserve administrator intent by **binding name**, not a transient node
name or PCI address. When a class disappears, offer a three-way comparison:
last applied mapping, current draft and new observations. Propose replacement
class IDs and port mappings only with unambiguous evidence. Flag conflicting
fields, preserve comments and unrelated edits, and require explicit approval
before restoring publication. Test simultaneous edits, ambiguous replacements,
a removed rail and rollback. No automatic reassignment in this release.
