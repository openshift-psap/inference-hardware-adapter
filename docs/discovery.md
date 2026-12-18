# Generate a candidate site profile

`adapter discover` takes a trusted local Playbooks `catalog.json`, an exact recipe ID, a target project and a kubeconfig. It writes one `DiscoveredBinding` YAML document to stdout. It uses Kubernetes GETs by default. Only explicit [packaged collection](#packaged-collection) creates temporary pods. Discovery does not save an approval or a manifest.

## Example: Kimi-K3 on Janus

Set `PLAYBOOKS` to the local Playbooks checkout with a built catalog, and `KUBECONFIG` to one file. Run from the adapter root:

```sh
mkdir -p build/candidates
uv run adapter discover "$PLAYBOOKS/.build/site/catalog.json" \
  --recipe kimi-k3-vllm-h200-pp2-tp8 --project kimi-k3 \
  --kubeconfig "$KUBECONFIG" --replay-ports 8 \
  --shared-units 1 --port-speed-mbps 200000 --all-to-all \
  > build/candidates/kimi-k3.yaml

uv run adapter inventory --profile build/candidates/kimi-k3.yaml \
  --kubeconfig "$KUBECONFIG"
```

The example uses the [previously tested network layout](research/r1-multus.md). `--replay-ports 8` explicitly supplies the legacy reference's missing port count for a manual replay. It does not turn the observed site speed into a recipe fact. The original reference lacks per-port speed, so the warning remains. Do not apply these example declarations to an unverified site.

## Packaged collection

Use `--collect-image fork` for the [pinned fork build](publishing.md#passive-collector).
The adapter resolves the alias locally to an immutable GHCR digest, checks
the reported collector revision and stores the actual digest in the snapshot.
It never follows a moving branch or tag. For disconnected installations,
pass a trusted mirror reference ending in `@sha256:<64 hex digits>` instead.
The same revision check applies when mirroring the pinned digest. See the
[fork build instructions](https://github.com/thameem-abbas/rhaii-cluster-validation/blob/d25ceadc667b32919e862f4674b54d4bfd62acfd/deploy/inventory/README.md)
for a custom build. Set `COLLECT_NS` to a private collection namespace.
This Janus example assumes the reviewed legacy layout and prior reachability
declaration. The output directory must be new.

```sh
umask 077
mkdir -p build/candidates
uv run adapter discover "$PLAYBOOKS/.build/site/catalog.json" \
  --kubeconfig "$KUBECONFIG" --recipe kimi-k3-vllm-h200-pp2-tp8 \
  --project kimi-k3 --node-type h200-8-roce-rhaii \
  --replay-ports 8 --shared-units 1 --all-to-all --advertised-speed-mbps 400000 \
  --collect-image fork --collect-namespace "$COLLECT_NS" \
  --collect-scope guest --collect-output build/private-run-01 \
  > build/candidates/packaged.yaml
```

Use `physical-host` only on confirmed bare metal. Override `--collect-runtime`
(`nvidia`) and `--collect-account` (`default`) if needed. The adapter schedules
one pod per selected node sequentially, checks its assignment and identities,
reads its JSON log, requests deletion with a pod UID precondition, and checks
the Node UID again. The image reference participates in the evidence digest.
Replace all `--collect-*` flags with repeated `--snapshot` paths to replay
the exact saved evidence, including for a subsequent GPUDirect review.

`--collect-gpu-taint VALUE` adds an exact `Equal` toleration for
`nvidia.com/gpu=VALUE:NoSchedule` to collector pods only. It neither sets
taints nor changes serving manifests. Other workloads with an `Exists`
toleration can still schedule; this does not establish exclusive ownership.

The pods have a 90-second active deadline. If interrupted, inspect pods
labelled `app.kubernetes.io/name=rhaii-inventory` in the collection namespace
and remove abandoned pods. An incomplete run may leave partial private files.
See [launcher permissions](permissions.md#packaged-collector).

## Evidence and selection

| Input | How it is resolved |
|---|---|
| Playbooks | Require one unblocked RHOAI 3.6 entry. Pin the catalog source commit, canonical hardware profile signature and exact manifest digest. Check the model's hardware profile against the single TP stage or both PP stages. A local build's commit alone does not attest a clean checkout. |
| GPU nodes | Read NVIDIA product labels, physical and allocatable counts, Ready state, sharing and MIG status. Derive a selector for one homogeneous matching pool. When several instance types match, use `--instance-type`. Keep spare matching nodes. |
| CPU and memory | Report the lowest allocatable supply across the selected nodes. The recipe's per-role requests remain unchanged. |
| Shared RDMA | Match the explicit prefix/name of a ready `mellanox.com/v1alpha1` NIC policy's shared plugin pool to resources advertised on every node. Choose `--shared-resource` if ambiguous. Inventory requires list access to these policies for this path. Advertised slots never determine per-pod consumption. |
| Network attachments | List project NADs. Select host-device entries with distinct PCI addresses in PCI order. Supply repeated `--nad NAME` in desired rail order to select only participating ports. Reject duplicate writers and count mismatches. PCI addresses alone cannot prove RDMA connectivity or physical port independence. |

Single-node recipes without a network requirement skip all network queries. Automatic generation currently supports NVIDIA whole-node TP and two-node TP × PP2 with shared RoCE. SR-IOV per-port mappings still use explicit administrator-supplied profiles.

## Optional passive RHAII snapshots

With the `feat/passive-hardware-inventory` validator fork built on each
selected Linux node, an administrator can collect a private observation
locally. Use the current Kubernetes Node UID from a trusted source at capture
time, not a subsequent lookup by hostname. Choose `guest` or `physical-host`
for the actual scope.

```sh
umask 077
bin/rhaii-validator inventory --node-uid "$NODE_UID" --scope guest > node.json
```

Inspect `issues` and timestamps. Supply exactly one trusted snapshot per
selected node to `adapter discover` with repeated `--snapshot` options,
for example `--snapshot node-a.json --snapshot node-b.json`. Do not pass
`--domain-sizes` or `--port-speed-mbps` when deriving these facts. If supplied
alongside evidence, the declared values must agree.

The adapter checks the UID set, GPU identities and complete directional
peer matrix. Each NVLink domain must be fully connected. Two isolated
groups of four yield `[4, 4]`, not TP8. The collector reports the visibility
of the current machine; a generic H200 product name does not prove SXM.

For host-device RoCE, match each NAD's PCI address to one active Ethernet
RDMA port per node. Preserve the lowest observed rate for that specific
port across the pool. Refuse ambiguous multi-port PCI functions rather
than guessing which port was selected. Missing, conflicting or incomplete
snapshots stop generation; omitting snapshots retains manual discovery.

The generated profile contains only digests of the private evidence and
membership, plus the derived topology and rates. A changed Node UID or
NAD-to-PCI mapping requires new discovery before approval. The reader
does not watch hardware: recapture and regenerate after changes. The
snapshot is not an approval, a connectivity test or proof of GPUDirect.
Keep raw files out of Git and the dashboard directory.

On [Janus](research/r5-janus-live.md), the PCI-addressed adapter produced the
same result with isolated and host networking. The isolated pod could not
identify host netdevice names; those are not required for this binding.

## Administrator decisions

`site.accelerator` is the proposed recipe identity, not proof of a specific SKU or interconnect. Confirm form factor independently. Without snapshots, declare `--domain-sizes 8` only after confirming one full eight-GPU NVLink domain per node. A split `--domain-sizes 4 4` blocks unqualified TP8.

For shared RoCE, `--shared-units`, `--port-speed-mbps`, `--all-to-all` and `--exclusive-ports` are site inputs, not automatic observations. The [whole-node policy](hardware-inventory-contract.md#shared-rdma-versus-sr-iov) makes `--exclusive-ports` optional. Without it, review reminds administrators and users to coordinate unrelated NIC consumers. Regenerate with verified facts, then follow the [local approval workflow](inventory.md#2-review-the-revision). Use `--node-type` for a separate approval scope if testing alongside a saved binding for the same project and recipe.

Generated profiles always require live inventory and a matching approved revision for manifest review. Even if passed to the offline command, an unapproved candidate never produces YAML for deployment. For the local Playbooks launcher:

```sh
export ADAPTER_PROFILE="$PWD/build/candidates/kimi-k3.yaml"
export ADAPTER_KUBECONFIG="$KUBECONFIG"
"$PLAYBOOKS/start-server.sh"
```

The launcher is local and Git-ignored. Without it, pass the candidate as the sole `--profile` to [the runtime server](inventory.md#3-serve-the-playbooks-preview-locally). Restart after changing the file; reload after approval or revocation.

## Passive GPUDirect review

New RHAII snapshots include `stack`. Generate the candidate first, then
repeat discovery with the same snapshots and `--gpudirect-review FILE`.
Use a trusted, independently verified build compatible with the GPU,
driver and workload. Copying the snapshot into a review does not establish
OFED provenance. This first implementation assumes one build across the pool.

```yaml
snapshot:
  membership: "sha256:<membership>"
  evidence: "sha256:<evidence>"
reviewedAt: "2026-12-17T20:58:45Z"
registration: peermem
build:
  distribution: doca-ofed
  kernel: "5.14.0-687.65.1.el9_8.x86_64"
  nvidiaVersion: "580.126.20"
  mlx5Version: "2610.0.60"
  mlx5CoreSource: "<mlx5_core srcversion>"
  mlx5IbSource: "<mlx5_ib srcversion>"
  ibCoreSource: "<ib_core srcversion>"
  uverbsSource: "<ib_uverbs srcversion>"
```

`inventory` reports `dma-buf` and `peermem` separately. The adapter checks
every selected node, GPU and participating NIC and reports the union of
pool concerns. `mlnx-ofed` and `doca-ofed` require matching running versions;
confirmed `inbox` is unsupported by project policy. DMA-BUF also needs an
open module and kernel ≥5.12; peer memory needs a live, matching
`nvidia_peermem`. The initial GPU allowlist covers reviewed H100, H200 and
B200 model strings. Workload CUDA and communication-library compatibility
require separate review. See [NVIDIA prerequisites](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-operator-rdma.html).

Optional top-level `declared: true` can cover uncertain PCI paths only on
a supported stack. `declared: false` disables the selected method.
Record a known matching GPU transfer failure with `knownFailure: true`;
it blocks that method even with a positive declaration. Diagnostic
`--measurements` cannot establish validation. Review changes require fresh approval.

Only `network.gpudirect: required` in the source hardware profile gates
deployment on a reviewed `expected`, `declared` or `validated` method. Omission means
`unconstrained`. An explicit `NCCL_DMABUF_ENABLE: "0"` in a serving
container conflicts with a required DMA-BUF selection. The adapter does
not rewrite application settings or infer peer memory from that flag.

## GPU-buffer validation

Import a trusted test record with `--gpu-validation FILE` alongside the
original **pre-test** `--snapshot` files and `--gpudirect-review FILE`.
Validate the post-test pins separately before import. This is an offline
evidence input to discovery, not a benchmark launcher or log verifier.

```yaml
snapshot:
  membership: "sha256:<tested-membership>"
  evidence: "sha256:<tested-evidence>"
samples:
  - source: {nodeUID: "<node-a>", gpuUUID: "GPU-<a>", bdf: "0000:03:00.0", port: 1}
    destination: {nodeUID: "<node-b>", gpuUUID: "GPU-<b>", bdf: "0000:05:00.0", port: 1}
    registration: peermem
    benchmark: ib-write-bw
    buffer: gpu
    observedAt: "2026-12-18T06:15:02Z"
    outcome: passed
    measuredMbps: 386180
```

`bdf` is the participating NIC function; `port` is its RDMA port number.
Resolve the actual allocated GPU by UUID on each node. Use `peermem` or
`dma-buf` and a separate record per direction. A confirmed transfer failure
uses `outcome: failed` without `measuredMbps`; exclude setup and tooling
errors. Samples must fall between the latest input capture and import time.
Recapture after changes: snapshot pins include the running stack and
collector image, but a live Kubernetes read alone cannot detect driver drift.

`inventory` exposes `gpuTransfers` with snapshot-local aliases, not raw
node UIDs, GPU UUIDs or BDFs. GPU aliases use sorted UUIDs, not CUDA ordinals.
`passedPaths` counts distinct directed endpoint pairs for each method.
A failure takes precedence over a pass on the same path and blocks the
affected required method, even with a positive declaration. On a supported,
enabled stack only full coverage yields pool-wide `validated`. `fullMeshPaths`
is the conservative bound `nodes × (nodes − 1) × (GPUs × ports)²`, not a
request to benchmark every combination. Partial results retain the passive
or declared pool assessment. See the [Janus GPU tests](research/r5-janus-live.md#gpu-buffer-validation).

## Link rates and measured throughput

Keep all rates in decimal Mb/s. For example, the [Janus bandwidth run](research/r5-janus-live.md#follow-up-single-port-bandwidth-measured) reached a mean of 386,110 Mb/s on one path while both guest interfaces reported 200,000 Mb/s.

| Input | Meaning | Use |
|---|---|---|
| `source.network.referenceMbps` | Published recipe's reference rate per participating port | The only baseline. Never infer it from the target. |
| `--advertised-speed-mbps 400000` | Provider or administrator nominal rate per port | Sets `advertisedMbps`. A differing observed rate produces a nonblocking discrepancy. |
| RHAII `rateMbps` or `--port-speed-mbps 200000` | Guest/host observation per port | Sets `observedMbps` (legacy input `speedMbps` accepted). Use the lowest observed value for each slot across the selected pool. Compare with the recipe as an advisory, not a physical ceiling. |
| `--measurements FILE` | One-way payload samples between explicit endpoints | Diagnostic evidence only. Never substitute these for line rates, validate other ports or confer GPUDirect eligibility. |

First generate a candidate with the original snapshots. To associate a recorded test with that exact hardware, supply the same `--snapshot` arguments and a **private** YAML file like this on the next `discover` run. Replace both `snapshot` pins with those of the tested candidate and the node IDs with the endpoint UIDs recorded at measurement time. Do not retrospectively infer a UID from a node name.

```yaml
snapshot:
  membership: "sha256:<tested-membership-digest>"
  evidence: "sha256:<tested-evidence-digest>"
samples:
  - source: {nodeUID: "<source-uid>", bdf: "0000:03:00.0"}
    destination: {nodeUID: "<destination-uid>", bdf: "0000:03:00.0"}
    benchmark: ib-write-bw
    buffer: host
    observedAt: "2026-12-17T20:48:00Z"
    measuredMbps: 386120
```

Use `host` or `gpu` for the buffer. Record reverse runs as separate samples. A sample must resolve to two different members and participating PCI functions. The candidate stores local node aliases and NAD names, not raw UIDs or PCI addresses. `inventory` shows `portRates` and `measurements` separately. Changing the evidence changes the reviewed revision. A measurement faster than the reported slot minimum triggers an advisory, not automatic selection of a different network, a new speed or a changed manifest.
