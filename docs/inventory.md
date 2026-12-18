# Read-only inventory and runtime preview

The `inventory` command inspects the nodes selected by a **trusted local binding** or a [discovered candidate](discovery.md). It groups their hardware observations, checks the proposed network attachments and returns a content revision for review. It does not pick an arbitrary class, create labels, run a validation job or reserve devices.

## Offline GPU-to-port locality

Compare private [packaged collector snapshots](discovery.md#packaged-collection)
without a cluster connection, catalog or approved binding:

```sh
uv run adapter locality --snapshot build/private-run-01/node-0.json \
  --snapshot build/private-run-01/node-1.json --summary
```

Remove `--summary` for the complete YAML matrix. Use `--format json` for
automation. Nodes follow input order; each must have a distinct UID. Within
each snapshot `gpu` and `port` are zero-based positions in the original
arrays, not CUDA ordinals, NAD slots or HCA port numbers. Bridge aliases
are local to one snapshot. The report omits raw UIDs, UUIDs and PCI addresses.

Every observed port, including down ports, is paired with every GPU. Read
`numa` to look up CPU lists. `distance` is the GPU-to-port NUMA distance
from a complete, densely numbered table, not latency. `gpuLinks` and
`portLinks` count visible PCI links from each endpoint to the deepest
common bridge. A shared root alone gives no link counts. Missing or
inconsistent paths yield `sharedRoot: null`.

`visibleAcs` describes redirect bits on visible ancestor bridges only.
Unknown is not clear, and guest results cannot establish physical settings.
The report retains tied paths; it neither ranks ports nor changes deployment
eligibility. See the [Janus replay](research/r5-janus-live.md#offline-locality-replay).

## 1. Inspect a candidate

```sh
profile=fixtures/kimi-k3/rhoai-3.6/site.yaml
uv run adapter inventory --kubeconfig "$KUBECONFIG" --profile "$profile"
```

Use a single kubeconfig path and set the appropriate proxy environment. The provider uses `oc` or `--client kubectl` with `get --raw` only. It needs Node list access and, for a networked profile, list access to NetworkAttachmentDefinitions in the target project. These are operator-side reads, not permissions required by a dashboard user. It checks pagination, filters by selector and records only the referenced NADs. A denied, failed or incomplete read is an error, not an empty pool. Offline mode never runs a cluster command.

| Evidence | Interpretation |
|---|---|
| GFD product, count, sharing mode and MIG state | Require whole, dedicated NVIDIA devices and a homogeneous product, architecture and instance type. A product label alone cannot establish SXM or NVLink topology. |
| Node readiness, cordons and allocatable resources | Check every selected node. Use the actual node count and lowest per-node CPU, memory and shared RDMA supply. GPU units must match the declared exact shape. These are not free-device counts. |
| RoCE attachments | Match project, names, CNI type and distinct host-device PCI addresses for shared mode. Reject missing references and competing resource injection. SR-IOV requires dedicated per-port resource keys and matching available units. |
| Administrator assertions | Review the selector, accelerator variant, NVLink domains, physical port distribution, speeds, all-to-all reachability and ownership. Neither NAD presence nor resource counts prove these facts. |

Discovery proposes a pool but does not establish site policy. A discovered shared-RDMA binding additionally checks the ready `NicClusterPolicy` and includes the selected pool's configuration, policy UID and plugin version in its revision. Treat the fixture's class guarantees as examples. The Janus Kimi binding and the synthetic GLM selector are different targets.

## 2. Review the revision

An administrator reviews the binding, observed pool, actual NAD configurations and site requirements. The revision covers the binding, node UID set, observed decisions and referenced NAD UIDs, configurations and injector annotations. Reordering API responses or a timestamp-only refresh does not change it. Changing membership, mappings or class guarantees requires review again.

```sh
# Review the proposed binding and observed facts. Answer y only after review.
uv run adapter approve --profile "$profile" --kubeconfig "$KUBECONFIG"
uv run adapter inventory --profile "$profile" --kubeconfig "$KUBECONFIG"
uv run adapter check fixtures/kimi-k3/rhoai-3.6/reference.yaml \
  --profile "$profile" --kubeconfig "$KUBECONFIG"

# To withdraw a saved approval later, even without cluster connectivity:
uv run adapter revoke --profile "$profile" --kubeconfig "$KUBECONFIG"
```

Interactive approval rechecks inventory after confirmation. For an already reviewed hash, `approve --revision sha256:…` skips the prompt but still verifies the live revision. Never automatically approve a discovery result.

Records live under `${XDG_CONFIG_HOME:-$HOME/.config}/inference-hardware-adapter/approvals/`, scoped to resolved kubeconfig path, project, class and recipe. They contain a decision, timestamp, revision and binding identifiers. Use the same account and kubeconfig path for the CLI and preview. Inventory shows `localApproval` as `null` or a record with state `approved`, `stale` or `revoked`.

Without a matching pin, live evaluation reports `unapproved_revision` and withholds the manifest. A one-shot `--approved-revision` launch flag is honored only when no decision is stored for the scope. A saved revocation takes precedence. Local approval cannot override observed blockers and grants no Kubernetes permissions.

Optionally pass `--rhaii-report /path/to/report.json` to `inventory` to inspect the existing RHAII `gpu_nic_topology` results. The legacy format has no Node UID. Its timestamps and counts are diagnostic only, never joined by hostname or used to authorize a binding. Use [node-bound snapshots](discovery.md#optional-passive-rhaii-snapshots) with `discover` for topology and rate evidence.

## 3. Serve the Playbooks preview locally

After [building the preview](offline-cli.md#playbooks-dashboard-preview), run:

```sh
dashboard="$PLAYBOOKS/.build/dashboard"
uv run adapter serve "$dashboard/catalog.json" --dashboard "$dashboard" \
  --profile "$profile" --kubeconfig "$KUBECONFIG" --port 8000
```

Open `http://127.0.0.1:8000/`. The preview reads `/fixture.json`, an alias of `GET /v1/preview` when serving the dashboard. Without `--dashboard`, only the API is available. Use a dedicated build directory: its regular assets are served on loopback. The catalog and profiles are fixed at launch. Each live API request rereads local approvals and Kubernetes evidence. Reload the page after approving or revoking; restart for changed input files. The browser never receives the kubeconfig, raw Node records or full CNI configurations.

The API returns HTTP 200 for a completed assessment, including blocked reviews, 403 for denied reads, 503 for unavailable inventory and 422 for invalid review inputs. A failed live lookup never serves the static review as a fallback. This is a single-operator preview on a trusted workstation, not a shared dashboard backend.
