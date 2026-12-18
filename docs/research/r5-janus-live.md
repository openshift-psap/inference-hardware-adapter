# R5 · Direct passive inventory on Janus

**17 December 2026 · Passed on two IBM Cloud H200 VMs.** The actual
`rhaii-validator inventory` command ran in a temporary pod on each VM,
first with host networking and then without. The [adapter importer](../discovery.md#optional-passive-rhaii-snapshots)
produced byte-identical Kimi-K3 candidate profiles from both direct runs.
For this PCI-addressed binding, prefer **no host networking**. This is a
lab result for the installed NVIDIA management runtime, not a guarantee
for arbitrary clusters.

## Method

- Local build of `feat/passive-hardware-inventory` on base `76d83b7` with
  `CGO_ENABLED=0`, `-trimpath`, `-ldflags '-s -w -X main.version=76d83b7+passive-preview'`.
  Binary SHA-256: `8c2e7fb6a2c4969ac678b8189f3ba853f78ab7b2120103e0f3595f8de59aae45`.
- Each run used one temporary pod at a time. `runtimeClassName: nvidia`,
  `NVIDIA_VISIBLE_DEVICES=all`, `NVIDIA_DRIVER_CAPABILITIES=utility`.
  Janus had NVIDIA's management CDI configuration. GPU management visibility
  was intentional; the pods did not request GPUs, RDMA resources or claims.
- UBI 9 minimal image, non-root UID, read-only root filesystem, no privilege
  escalation, all Linux capabilities dropped, RuntimeDefault seccomp, no
  service-account token or hostPath. Requests: 50m CPU, 64 MiB memory.
  An `emptyDir` held the checksum-verified binary for this test only.
- The operator supplied the current Node UID and `--scope guest`. Check
  the pod assignment and Node UID before and after collecting JSON.
  See [permissions](../permissions.md#temporary-collector-pods-on-janus).

## Results per node

| Fact | Host network | Isolated pod network |
|---|---|---|
| NUMA | 2 domains, 80 vCPUs each | Identical |
| GPU | 8 H200s, 143,771 MiB each | Identical |
| Peer matrix | 56/56 directed `NV18` observations, one domain of 8 | Identical |
| RDMA | 8 active Ethernet ports, 200,000 Mb/s each | Identical |
| PCI | 8 distinct GPU/NIC shared roots in the guest | Identical |
| GID netdevice aliases | 8/8 visible | 0/8 visible; 8 partial-port issues |

The host-network result matched the [earlier replay](r5-janus-replay.md)
for all GPU, port, NUMA and Node UID records. The replay's different
collector version changed the evidence digest. Both direct runs used
the same binary and yielded identical membership and evidence digests.
The current binding joins by PCI address, not interface name. A binding
that needs an interface name must treat the isolated view as incomplete.

## Port speed discrepancy: 400 Gbps advertised, 200 Gbps guest-reported

IBM lists [Hopper 1](https://cloud.ibm.com/docs/vpc?topic=vpc-cluster-network-hopper-1-profile)
as 8 × 400 Gbps. Its [accelerated profile reference](https://github.com/ibm-cloud-docs/vpc/blob/master/vsi-profile-details-accelerated.md#vm-configuration)
describes CX-7 virtual functions backed by dedicated physical NICs, but the
specific `gx3d-160x1792x8h200` row lists dedicated cluster bandwidth as `N/A`.
The separate 200 Gbps instance bandwidth-cap column is not a per-port rate.

All 16 guest-visible interfaces reported `200000Mb/s` full duplex in
`ethtool`, `200000` in netdev sysfs and `200 Gb/sec (4X HDR)` in RDMA
sysfs. The link layer is Ethernet; `15b3:101e` identifies an mlx5 virtual
function. These views can share the same driver data. They establish that
the collector parsed the guest correctly, not the physical link speed, a
VF cap or achieved bandwidth. Retain 200 Gbps as a **guest observation**,
not an authoritative fabric rate. Verify the physical port and VF policy
with the provider before attributing a cause. The earlier connectivity
checks were not bandwidth benchmarks.

### Follow-up: single-port bandwidth measured

On 17 December 2026, run `iha-roce-bw-5b1bb8d` measured **386.11 Gb/s**
mean one-way payload bandwidth across six separate `ib_write_bw` runs.
This rules out a 200 Gb/s ceiling on the tested path. It is consistent with
a 400 Gb/s link; it does not establish the physical switch configuration
or why the virtual functions report 200 Gb/s.

| Message size | Queue pairs | A → B (Gb/s) | B → A (Gb/s) |
|---|---:|---:|---:|
| 64 KiB | 4 | 386.10 | 385.97 |
| 1 MiB | 8 | 386.12 | 386.17 |
| 1 MiB | 8 | 386.16 | 386.14 |

The endpoints used `mlx5_0` port 1 (attachment 8),
RoCEv2 GID 3, RDMA MTU 4096 and host memory. Each direction ran separately
for six seconds with dual-port mode off. CPUs were restricted to the local
NUMA domain (80–159). The command used perftest 6.30 from
`quay.io/opendatahub/odh-rhaii-validator-tools@sha256:fa94390acb3fb9fa776ddc50d7b20809250529f03600028d49c3ab9e0ba358cb`.

```sh
# Run once as server, then as client with the peer's port-8 IPv4 address.
taskset -c 80-159 ib_write_bw -d mlx5_0 -i 1 -x 3 --report_gbits \
  -s 1048576 -q 8 -D 6 -p 18988 -F
```

Only the tested HCA's transmit counters advanced on each VM. Sender TX
and peer RX deltas agreed to 0.01 GB on all runs. Afterward the guest still
reported `200 Gb/sec (4X HDR)`. Both temporary host-network pods used one
shared RDMA unit each, no GPUs and no secondary interface moves. They were
removed and the RDMA contexts released.

Keep separate facts for provider-advertised rate, guest-reported rate and
measured payload throughput. Flag this discrepancy for review. Do not copy
the measurement onto the other seven ports, infer aggregate throughput, or
use it to fill missing Playbooks reference metadata. Neither the Multus
data path nor GPU-buffer throughput was measured in this test.

An [offline replay](../discovery.md#link-rates-and-measured-throughput) using
the six saved rates and synthetic endpoint identities associated the results
only with slot `p7`. It preserved the missing exclusive-access blocker; adding
a synthetic declaration left only warnings in network matching. This was
not a live reapproval. See the [VF reporting investigation](janus-vf-speed-discrepancy.md).

## Passive GPUDirect stack check

On 17 December 2026 two additional isolated, non-root collector pods ran
`76d83b7+stack-preview` and were removed. On both guests the open NVIDIA
module and live `nvidia_peermem` reported `580.126.20`. All eight GPUs
were bound to `nvidia`; all eight participating NICs used `mlx5_core`
with a visible verbs association. The running `mlx5_core` version was
`2610.0.60`. In each DOCA driver container, `modinfo` resolved `mlx5_core`,
`mlx5_ib`, `ib_core` and `ib_uverbs` under `extra/mlnx-ofa_kernel`.
Each module's `vermagic` matched kernel `5.14.0-687.65.1.el9_8.x86_64`
and each `srcversion` matched its running counterpart.

With that [build review](../discovery.md#passive-gpudirect-review), both
registration methods cleared the stack checks. Both remained **unknown**:
ACS controls were unreadable, physical settings were hidden, and the
full set of GPU–NIC combinations included cross-root paths despite eight
local pairs. No capability declaration, benchmark or approval was made.
The earlier inference log is historical evidence, not a registration-specific
validation of this snapshot.

## Packaged collector

On 17 December 2026 `adapter discover --collect-image` ran
`76d83b7+inventory.1` on both VMs, using the private OpenShift image
`sha256:8721782ff16b1b1716d3201ccc81a2245d7e144ca97a65037d0fe8a4dd7c38a4`.
The default service account and required `restricted-v2` SCC worked with
no host networking, volumes, device requests, token or exec. Both snapshots
matched the previous stack run for node identity, GPUs, ports, NUMA, stack
and issues. The isolated view still omits host netdevice names. Replaying
the [saved snapshots](../discovery.md#packaged-collection) yielded byte-identical
candidate YAML. The collector pods, BuildConfig and build were removed;
the private ImageStream remains. The launcher used an existing operator
identity; the minimal launcher Role was not separately bound and tested.

## Offline locality replay

On 18 December 2026, [adapter locality](../inventory.md#offline-gpu-to-port-locality)
replayed the two packaged guest snapshots from 17 December. Per VM, 32 of
64 GPU–port pairs were same-NUMA and 32 remote. Eight shared a visible
root and bridge, covering each GPU and port exactly once. Each of those
eight paths had two visible links on either side of the deepest common
bridge and NUMA distance 10. The other 56 crossed roots. ACS was unknown
on all 64 paths. These are guest observations, not bandwidth measurements
or a physical pairing guarantee. Bare-metal comparison awaits test access.

## GPU-buffer validation

**18 December 2026 · Four successful one-way transfers.** Each temporary
host-network pod requested one dedicated H200 and one shared RDMA unit.
The harness matched each allocated GPU UUID to its local shared-root NIC
(`mlx5_7` port 1, attachment 1). It used the same pinned perftest 6.30
image as the host test, RoCEv2 GID 3, eight queue pairs, 1 MiB messages
and six seconds per direction. Dual-port mode was off.

| Registration | A → B (Gb/s) | B → A (Gb/s) |
|---|---:|---:|
| CUDA peer-memory path (`--use_cuda=0`) | 386.18 | 386.15 |
| Explicit DMA-BUF (`--use_cuda=0 --use_cuda_dmabuf`) | 386.16 | 386.17 |

Both endpoints logged `CUDA_MEM_DEVICE` in all four runs. Only the
DMA-BUF runs logged DMA-BUF use. The peer-memory attribution uses the
legacy CUDA registration mode and live matching `nvidia_peermem`, not a
kernel trace. TX and peer RX counter deltas agreed to 0.01 GB per run.
Both test pods were removed and the pre/post discovery candidates matched.

[Importing the four results](../discovery.md#gpu-buffer-validation) counted two
directed passes per method. This validates one GPU–NIC pair on each guest
in both directions, not all GPU combinations, Multus operation, or the
physical ACS settings. Both pool assessments remain `unknown`. The earlier
host-memory benchmark used a different attachment. No approval was saved.

## Recipe-independent class discovery

**18 December 2026.** Read-only [class discovery](../classes.md) returned
one two-node H200 candidate both with and without snapshots. With the
post-test snapshots each member had one eight-GPU domain, 56 directed
NV18 peers and eight active 200 Gb/s guest-reported RDMA ports. Each
advertised eight standard GPUs and eight shared RDMA units. All eight
composite GPU–NIC offers per node matched distinct snapshot endpoints and
shared guest PCI roots. GPU-only composite rows were excluded. Without
snapshots, endpoint matching and topology remained unknown.

No SR-IOV VF allocation offer was observed. The 64-VF design was checked
with synthetic node states only. Form factor, allocation coordination,
project attachments and fabric eligibility remain administrator decisions.
No composite claim was allocated and no class was approved or published.

## Catalog screening

**Current result · 18 December 2026.** After separating hardware and
platform screening, the Ready DataScienceCluster reported RHOAI 3.6.0.
With a temporary SXM decision the CLI and HTTP endpoint agreed on all 19
entries. Hardware profiles alone yielded nine fits, five mismatches and
five indeterminate results. The combined shortlist contained the three
3.6 entries below followed by `glm-5.2-fp8_h200_agentic` targeting 3.5.
All four had a scheduling-taint advisory at test time. All three 3.5 entries
carried the version warning; GLM-5.2 PP2 and Qwen3 PP2 remained indeterminate
alongside Kimi-K3 because network information was incomplete. Eleven vLLM
artifacts and one unsupported RHOAI layout remained outside the artifact
adapter. No older recipe was deployed.

### Historical baseline with a fixed 3.6 filter

On 18 December 2026, an isolated temporary local store simulated an SXM
hardware approval against live Janus Node/provider reads and the post-test
snapshots. The [catalog matcher](../classes.md#catalog-wide-matching) screened
19 entries at Playbooks source `677ce00d885a91274141c282f105746bf07acbb3`.

| Result | Entries | Reason |
|---|---:|---|
| Compatible with warnings | 3 | DeepSeek V4.1 Flash TP8, GLM-5.3 Flash TP8 and Nemotron 3 Ultra TP8 fit structurally. Scheduling taints were present at read time. |
| Indeterminate | 1 | Kimi-K3 PP2 × TP8 lacked reference port count, per-port speed and a reviewed project network binding. |
| Unsupported | 15 | Fourteen targeted other platforms or versions. GLM-5.3 DEP8 used an unsupported parallelism layout. |

The CLI and HTTP reports were identical. Revoking the temporary decision
withheld matches on the next API request. No persistent Janus approval,
cluster write, workload or inference result was produced by this comparison.

## Adapter and cleanup

The adapter received neither `--domain-sizes` nor `--port-speed-mbps`.
It derived `[8]` and all eight 200 Gbps rates. The legacy eight-port
reference, one shared unit per pod and all-to-all declaration were inputs,
not discoveries. Exclusive port access and operator approval remain unset;
the missing reference speed warning remains. No automatic deployment or
eligibility claim follows.

All four original passive collector pods were deleted and absence checked. No validation
jobs, bandwidth tests, model deployments, host installations, RBAC or SCC
changes. Raw snapshots stay outside Git. Repeat on confirmed bare metal
before generalizing. This check does not establish GPUDirect readiness.
