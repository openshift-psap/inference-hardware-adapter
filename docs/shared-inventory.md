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
Per-role overrides, SR-IOV and composite publication are follow-up work.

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
shared match --catalog "$PLAYBOOKS/.build/site/catalog.json"
```

`review` does not write. Actions are `add`, `edit`, `remove`, `revalidate`,
`restore` or `unchanged`. `apply` recomputes the review and refuses a changed
digest or any blocked proposal. It never submits a serving workload. The
Python equivalent is `SharedInventory(Kubernetes(path), namespace)` with
`refresh`, `review`, `apply`, `catalog` and `match` methods.

`catalog` reads only the public projection. `match` is an administrator
operation: it rechecks the private decision and live evidence before
screening a Playbooks catalog. A class match does not authorize deployment.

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
| Node replaced, driver changed in fresh snapshots, provider or NAD mapping changed | Withhold the affected name, keep its applied settings and reasons, and leave other valid entries published. |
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
