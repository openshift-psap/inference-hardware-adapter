# Inference hardware adapter

Use the Python library, CLI or local HTTP API to discover GPU hardware classes
on Kubernetes and OpenShift. Operators can review candidates locally or publish
approved node types for other tools to consume. Neither workflow requires a
recipe catalog. The adapter does not reserve devices or deploy workloads.

## Current status and next steps

- **Released:** [Alpha 5](docs/publishing.md#alpha-5--20-december-2026) is a
  prerelease with a Python wheel, Helm chart and container image. It adds
  capability export, offline matching and placement constraints.
- **Verified on Janus:** Operators discovered a two-node H200 class and
  preserved the approved shared RoCE mapping across refreshes. The installed
  chart now uses Alpha 5 with the organization-hosted collector pin.
  [Alpha 5 verification](docs/research/README.md#current-handoff)
  separately confirmed that offline and live results agreed for all 19 entries.
- **Experimental:** Composite GPU–NIC pairs passed single-worker allocation
  checks. Isolation, reuse and multi-node operation still need qualification.
- **Next:** Repeat the Helm installation with a second operator and qualify
  additional allocation strategies. An administrator UI is planned; today
  the review API is read-only.

[Architecture map](docs/architecture-map.md) · [Discovery flow](docs/architecture-map.md#2-hardware-discovery) · [Inventory design](docs/hardware-inventory-contract.md) · [Roadmap](docs/architecture-map.md#5-roadmap)

## What do I need to enable?

Start with the devices a pod needs. [The operator guide](docs/enablement.md)
shows which facts IHA discovers and what an administrator needs to supply.

| Stage | What the pod gets | What to record |
|---|---|---|
| 1. GPUs only | Dedicated GPUs through a device plugin | Class, name and verified GPU form factor |
| 2. Whole-node RDMA | All GPUs on a worker and access to every participating RDMA port | Fabric, project, resource units and ordered Multus attachments for RoCE. InfiniBand discovery is separate from binding support. |
| 3a. Native Dynamic Resource Allocation (DRA), planned | GPU and NIC requests in one `ResourceClaimTemplate` when placement is coupled | Device classes, selectors and cross-request constraints |
| 3b. Composite DRA (lab use) | Driver-managed GPU–NIC pairs | Project and fabric for the composite RoCE driver |

The hardware information builds up. The allocation methods are alternatives.
We use composite DRA extensively in the lab because workloads can request
GPU–NIC pairs with a single resource key. It is not a product-supported
path for RHOAI or OpenShift.
Our [approval policy](docs/enablement.md#approval-policy) treats ordinary
network information as additive. Moving to DRA requires a planned migration
and reapproval of affected bindings. If upgrading from Alpha 5, [update
existing class IDs](docs/shared-inventory.md#upgrading-from-alpha-5)
before changing network providers.

## Terminology

**From discovery to publication**

- A **node** is one Kubernetes worker. Discovery groups nodes with the same
  GPU and host shape into a [hardware class](docs/classes.md#what-a-candidate-means).
  `classId` identifies that shape; `revision` also reflects membership and GPU evidence.
  Allocation offers are checked separately.
- A **candidate** is a discovery result for review. **Local approval** records
  an operator's decision about a specific class revision and GPU form factor.
  **Shared approval** is separate: an operator reviews and applies staged bindings.
- An **allocation offer** describes how a provider exposes devices. Offers can
  overlap, so don't add their counts. A **strategy** is the allocation method
  the administrator chooses. A [shared binding](docs/shared-inventory.md#operator-workflow)
  associates a class with a name, form factor and any chosen network settings.
- An **approved node type** is the published catalog entry. Its **selector**
  (`nodeSelector`) lists labels a node must match. The matching nodes form
  the **pool**. The name identifies the entry; it doesn't select nodes.

For example, the selector for `h200-8-roce` could match two workers with
eight GPUs each. That **structural capacity** supports eight GPUs per worker,
not sixteen on one worker. **Current availability** is how many are free
right now. The catalog doesn't track that or guarantee a pod can start.

**Where the data lives**

| Term | Contents |
|---|---|
| Private inventory (`iha-inventory`) | Node snapshots, applied bindings and reasons for withholding entries |
| Staging (`iha-staged`) | The administrator's proposed set of bindings, including unfinished edits |
| Published catalog (`iha-catalog`) | Approved node types and selectors for consumers |
| Portable capability snapshot (`shared export`) | Point-in-time hardware and placement evidence for offline matching, distinct from private per-node `--snapshot` files |

**Hardware terms:** GPU means graphics processing unit; NIC means network
interface card. RDMA (remote direct memory access) lets machines access
memory across a network. RoCE carries RDMA over Converged Ethernet.
The [RHAII Cluster Validation collector](docs/publishing.md#passive-collector)
provides the private node snapshots.

## Discover hardware classes

From the [repository](https://github.com/openshift-psap/inference-hardware-adapter)
root, use Python 3.11+ and [uv](https://docs.astral.sh/uv/). For cluster
commands, set `KUBECONFIG` to one file and configure any required proxy.
These examples use `kubectl`; omit `--client kubectl` to use `oc`.

```sh
uv sync --locked
uv run adapter classes discover --kubeconfig "$KUBECONFIG" --client kubectl
```

[Discovery](docs/classes.md) reads Nodes and allocation offers without
starting a collector. The YAML `HardwareClassCandidates` report groups
similar nodes. Check `providerErrors` for incomplete reads and
`approvalBlockers` before selecting a class. Allocatable resources are
not free capacity. Use `--format json` for automation.

### Add private node snapshots

If you have [node-bound RHAII snapshots](docs/discovery.md#optional-passive-rhaii-snapshots),
set `SNAPSHOT` to a trusted node JSON file. Repeat `--snapshot` for additional
nodes. The first command compares GPU-to-port paths **offline**; the second
joins topology evidence to live Kubernetes observations.

```sh
uv run adapter locality --snapshot "$SNAPSHOT" --summary
uv run adapter classes discover --kubeconfig "$KUBECONFIG" --client kubectl \
  --snapshot "$SNAPSHOT"
```

### Approve a class locally

Copy `CLASS_ID` and `REVISION` from the reviewed class's `classId` and
`revision`. Set `FORM_FACTOR` to the independently verified value (for
example, `SXM` or `PCIE`). Supply the same snapshot set used for review.

```sh
uv run adapter classes approve --kubeconfig "$KUBECONFIG" --client kubectl \
  --snapshot "$SNAPSHOT" --class-id "$CLASS_ID" --revision "$REVISION" \
  --form-factor "$FORM_FACTOR"
```

The CLI rechecks the revision and saves a [local hardware decision](docs/classes.md#local-hardware-approval)
scoped to the kubeconfig path. Keep `decisionId` for revocation. Rediscover
to check `localApproval.state` after changes. This decision covers hardware
only; it does not publish a node type or approve networking.

### Integrate the review API

Use the same candidate report in Python:

```python
import os
from pathlib import Path
from inference_hardware_adapter import ApprovalStore, Kubernetes, review_classes

reader = Kubernetes(Path(os.environ["KUBECONFIG"]), executable="kubectl")
report = review_classes(reader, ApprovalStore(reader.kubeconfig), snapshots=[])
```

Or start the [loopback review API](docs/classes.md#class-review-api):

```sh
uv run adapter classes serve --kubeconfig "$KUBECONFIG" --client kubectl --port 8766
# In another terminal:
curl -fsS http://127.0.0.1:8766/v1/classes
```

Each GET refreshes Kubernetes observations. Optional `--snapshot` files
load at startup. This read-only endpoint includes unapproved candidates;
use the shared catalog below for approved names and selectors.

## Publish a shared catalog

[Shared publication](docs/shared-inventory.md) is independent of local approvals. Install the
[Helm chart](deploy/README.md), grant [component permissions](docs/permissions.md)
and set `NS` to the inventory namespace. The chart seeds three ConfigMaps;
operators manage their contents outside Helm. `refresh` updates private
`iha-inventory` and rechecks previously applied bindings without touching
drafts. Supplying snapshots **replaces the full set**; repeat `--snapshot`
for every node, or omit it to reuse stored evidence.

```sh
shared() { uv run adapter shared "$@" --namespace "$NS" --kubeconfig "$KUBECONFIG" --client kubectl; }
shared refresh --snapshot "$SNAPSHOT"
shared review
```

Copy a `classId` from review. Follow the [binding example](docs/shared-inventory.md#operator-workflow)
to edit `data.bindings.yaml` with a stable name, verified form factor and
any network declarations. The draft represents the complete desired set:
removing an entry proposes withdrawal.

```sh
kubectl --kubeconfig "$KUBECONFIG" -n "$NS" edit configmap iha-staged
shared review
```

Inspect changes and blockers. Set `REVIEW_REVISION` to the **top-level**
`revision` from this review. Apply rejects changed or blocked proposals.

```sh
shared apply --revision "$REVIEW_REVISION"
shared catalog
```

`shared catalog` reads only the published `NodeTypeCatalog` in `iha-catalog`.
Python callers can use `SharedInventory(reader, namespace).catalog()`.
For a point-in-time copy with additional placement and hardware evidence,
run with reviewer access:

```sh
umask 077
shared export > capabilities.yaml
```

This [capability snapshot](docs/shared-inventory.md#export-capabilities-for-offline-matching)
excludes drafts, withheld classes and raw device IDs. It is distinct from
private `--snapshot` input. Re-export after cluster or publication changes.

### Container images

The [adapter image workflow](.github/workflows/adapter-image.yml) tests the
CLI and chart, then publishes Linux amd64 images to
[`ghcr.io/openshift-psap/inference-hardware-adapter`](https://github.com/orgs/openshift-psap/packages/container/package/inference-hardware-adapter). Use the immutable
`refresh.image` reference from the successful Actions run in the
[Helm chart](deploy/README.md). See [publishing](docs/publishing.md)
for tag rules and package visibility. The optional [passive collector](docs/publishing.md#passive-collector)
uses a separate image, [`ghcr.io/openshift-psap/rhaii-inventory`](https://github.com/orgs/openshift-psap/packages/container/package/rhaii-inventory).

## Design documents

| Document | Review focus |
|---|---|
| [Permissions by component](docs/permissions.md) | Kubernetes verbs, local device access, privileged diagnostics and deployment boundaries |
| [Offline GPU–NIC locality](docs/inventory.md#offline-gpu-to-port-locality) | Compare all observed GPU–port paths, NUMA distances and visible PCI bridges |
| [Architecture and phases 0–5](docs/distributed-inference-inventory.md) | Provider boundaries, hardware discovery and deployment decisions |
| [Inventory contract and label matrix](docs/hardware-inventory-contract.md) | Node classes, selectors, administration and proposed deployment profiles |
| [Draft JSON Schema](docs/hardware-inventory-v1alpha1.schema.json) | `NodeTypeCatalog` and `HardwareInventory` only |
| [Working notes and research status](docs/research/README.md) | Live evidence, persistent attachments, pending decisions and next checks |

## Inference Playbooks integration

The current recipe matcher and manifest renderer target
[Inference Playbooks](https://github.com/openshift-psap/inference-playbooks).
Matching screens recipes against hardware. Rendering checks a pinned
`LLMInferenceService` against a site binding and preserves serving arguments.
The [supported shapes](docs/offline-cli.md#static-inputs-and-trust-boundary)
are single-node tensor parallelism and uniform two-node pipeline parallelism
with RoCE.

### Review a pinned manifest offline

The bundled Kimi-K3 fixture reproduces the [manually deployed Janus reference](docs/research/phase-0-janus.md)
without a cluster or a separate checkout:

```sh
KIMI=fixtures/kimi-k3/rhoai-3.6
uv run adapter check "$KIMI/reference.yaml" --profile "$KIMI/site.yaml"
uv run adapter render "$KIMI/reference.yaml" --profile "$KIMI/site.yaml"
uv run adapter render "$KIMI/reference.yaml" --profile "$KIMI/site.yaml" --format yaml
uv run pytest -q
```

`check` prints the class decision. `render` returns JSON with reasons, input digests and, on success, the exact object, its canonical SHA-256 and a field-level diff. `--format yaml` prints only a successful manifest on stdout; reasons go to stderr. There is no deploy command. See [CLI inputs, limits and examples](docs/offline-cli.md).

### Match a built catalog

Set `PLAYBOOKS` to a checkout containing the built site catalog. Choose
either [locally approved classes](docs/classes.md#catalog-wide-matching)
with the original snapshots, or the offline capability export from above:

```sh
CATALOG="$PLAYBOOKS/.build/site/catalog.json"
uv run adapter classes match --catalog "$CATALOG" --kubeconfig "$KUBECONFIG" \
  --client kubectl --snapshot "$SNAPSHOT"
uv run adapter shared match --catalog "$CATALOG" --capabilities capabilities.yaml --project chat
```

Offline exports support matching only. To render from a published binding,
use [live shared match and render](docs/shared-inventory.md#resolve-an-approved-binding-for-a-recipe)
to recheck the approved node type and target project.

### Discover and approve a recipe profile

Use [read-only profile discovery](docs/discovery.md) with `oc` as shown below.
Optional [packaged RHAII collection](docs/discovery.md#packaged-collection)
requires additional options and permissions; `--collect-image fork` selects
the [digest-pinned RHAII fork image](docs/publishing.md#passive-collector).

```sh
uv run adapter discover "$PLAYBOOKS/.build/site/catalog.json" \
  --recipe glm-5.3-flash-h200-x8-mtp3 --project chat \
  --kubeconfig "$KUBECONFIG" > candidate.yaml
```

Inspect a generated candidate or an existing site file before [approving its binding revision](docs/inventory.md):

```sh
profile=candidate.yaml
# Read-only: inspect candidates and the revision for administrator review.
uv run adapter inventory --kubeconfig "$KUBECONFIG" --profile "$profile"
# Review and save the exact revision locally, then reload the dashboard.
uv run adapter approve --kubeconfig "$KUBECONFIG" --profile "$profile"
```

### Experimental dashboard integration

The draft ConfigIQ plugin on Janus hosts **Recipes** with Inference Playbooks
as the source. [Dashboard checks](docs/research/README.md#current-handoff)
covered browsing and live review. Edited deployments, model readiness and
inference still need verification. The [first-stage plan](docs/first-stage.md)
defines two paths:

- **Quick deploy:** preserve a compatible recipe and adapt only site-specific settings.
- **Size with ConfigIQ:** go straight to sizing when no suitable recipe exists or the user wants to customize. Pass the model and user intent; ask for service-level objectives in ConfigIQ.

The plan calls for a common manifest review before RHOAI manages the deployment.

### Fixtures and validation

| Document | Review focus |
|---|---|
| [Phase 0: Kimi-K3](docs/phase-0-multi-node-manifests.md) | RHOAI 3.6, two eight-GPU H200 nodes, TP8 × PP2 |
| [Reference and adapted manifests](fixtures/kimi-k3/rhoai-3.6/README.md) | Manual Janus candidate, reviewed differences and strict dry-run result |
| [Single-node GLM-5.3-Flash fixture](fixtures/glm-5.3-flash/rhoai-3.6/README.md) | TP8 × one replica, no RDMA, full versus split NVLink domains |

- [x] Review the pinned Kimi-K3 manifest diff, then demonstrate [live inference on Janus](docs/phase-0-multi-node-manifests.md#phase-0-exit-criteria) with whole-node GPU pods and shared RDMA.
- [ ] Demonstrate a compatible profile, a missing network binding and a customization request. Confirm that a shared RDMA resource count alone cannot establish equivalence to composite GPU–NIC pairs.
- [ ] Review the catalog and site-binding boundary with both consumer projects. Record known limitations and the tested revisions.

See the [transfer review](docs/transfer-review.md) and [first-release scope](docs/distributed-inference-inventory.md#first-release-scope) for the separate product qualification criteria.

The Playbooks fixtures retain their [upstream MIT notice](fixtures/kimi-k3/rhoai-3.6/LICENSE.playbooks).

## License

Licensed under the [Apache License, Version 2.0](LICENSE) (`Apache-2.0`).
