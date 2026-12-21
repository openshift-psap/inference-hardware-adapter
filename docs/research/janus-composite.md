# Janus · Live composite admission and preparation

**20 December 2026 · One, two and eight pairs passed on one H200 guest.** This follows
the [alpha 4 manifest replay](janus-helm.md#composite-target-replay).
Each live check used a separate temporary Pod in `kimi-k3`, not a model deployment.
The approved `h200-8-roce` binding remained on shared RoCE.

## Test and observations

Both workers were Ready. All 16 GPUs reported zero utilization and memory
use, both nodes had eight active RDMA ports with zero user contexts, and
no competing resource requests or claims were observed. On one worker
the test launched a non-root, tokenless, time-limited Pod with a read-only
root filesystem. The only device resource was:

```yaml
resources:
  requests:
    composite.dra.io/gpu-nic-pair: "1"
  limits:
    composite.dra.io/gpu-nic-pair: "1"
```

The probe also requested 100m CPU and 128 MiB memory. It used
`quay.io/opendatahub/odh-rhaii-validator-tools@sha256:fa94390acb3fb9fa776ddc50d7b20809250529f03600028d49c3ab9e0ba358cb`
for device inspection. No Multus selection, extra GPU or RDMA resource,
host networking, custom claim or runtime class was supplied.

| Check | Live result |
|---|---|
| Admission | The webhook marked the pod mutated, removed the synthetic request and limit and wired one `ExactCount: 1` request for `composite-gpu-nic-pair` through a generated ResourceClaimTemplate. The observed SCC was `openshift-ai-llminferenceservice-multi-node-scc`. |
| Scheduling | Pod reached Ready on the selected worker. The `composite.dra.io` parent and both delegated claims (`gpu.nvidia.com`, `dra.net`) identified the same component pair. |
| GPU | `nvidia-smi` saw exactly one GPU. Its UUID and PCI function matched the pre-test host inventory and composite offer. |
| NIC | `net0` was up with the selected NIC's PCI address, expected IPv4 address and MTU 9000. The GPU and NIC shared the advertised guest PCI root. |
| RDMA | Matching verbs device exposed; port active, Ethernet, GID index 3 mapped to `net0`, RoCEv2 and the expected IPv4 address. |

## Multi-pair results

After checking that the worker was idle, the same probe ran with two
pairs, then eight pairs. Each pod requested its pair count in both
requests and limits, with 100m CPU and 128 MiB requested and a 1 GiB
memory limit. No additional device keys, claims or Multus selections
were supplied. The webhook generated one template per pod with one
`ExactCount: 1` request per pair, and the container referenced each request.

| Pairs requested | Parent claims | GPU shadow claims | NIC shadow claims | Matched GPU and NIC identities | Pod interfaces |
|---:|---:|---:|---:|---:|---|
| 1 | 1 | 1 | 1 | 1/1 | `net0` |
| 2 | 1 | 2 | 2 | 2/2 | `net0`–`net1` |
| 8 | 1 | 8 | 8 | 8/8 | `net0`–`net7` |

Both multi-pair pods reached Ready. For every pair the two delegated
devices matched the parent allocation and shared a guest PCI root.
The visible GPU UUIDs and PCI functions matched the assigned set exactly.
Each interface was up with its expected PCI function, IPv4 address, MTU
9000, exposed verbs device and active Ethernet RoCEv2 GID 3. Checks used
device identities, not an assumed correspondence between GPU and NIC indices.

**Teardown is asynchronous.** After the two-pair pod and its claims were
gone, the first host read still lacked both moved interfaces. They returned
without intervention. The published pairs also regained their IPv4
attributes. Before reusing the worker, verify host links, addresses and
device offers separately from claim deletion. The eight-pair run checked
for restoration with a bounded wait.

After both runs the host's captured interface names, IPv4 addresses, MTUs,
link states, HCA associations, policy rules and default route matched
baseline. All eight offers were present with IPv4 addresses on each VM.
No test pods, templates or claims remained. All 16 GPUs were idle at final
readback. The reviewer reported the existing shared binding active and
unchanged with zero blockers.

## Concurrent allocation

Four two-pair pods reached Ready on one worker. The saved 20 claims
showed four parent allocations and 16 matching delegated devices, with
eight distinct GPUs and eight distinct NICs paired by guest PCI root.
The verification harness failed on a missing PCI normalization helper
before completing in-pod checks. Independent teardown and reuse were
not exercised.

Cleanup removed the test pods, templates and claims. Both workers had
eight idle GPUs and eight active ports with zero user RDMA contexts.
On the test worker all eight host interface names changed. Comparing
by PCI function, the HCA, IPv4 address, MTU and link state matched;
the only changed composite offer attribute was `nic/ifName`. The eight
approved host-device attachments use PCI addresses. Reviewer readback
reported the binding unchanged with no blockers. Further testing paused;
this does not establish in-pod isolation or exact host restoration.

## Cleanup and limits

The temporary Pod and remaining generated ResourceClaimTemplate were
deleted. The parent and two shadow claims disappeared. Both workers
advertised eight composite pairs again. All eight GPUs on the test node
were idle and the eight RDMA ports active with zero user contexts.

**One host difference remained:** the returned NIC's connected IPv4 route
metric changed from 121 to 126. The captured link names, IPv4 addresses,
MTUs, operational states, HCA associations, IPv4 policy rules, default route
and all other captured IPv4 route fields matched baseline. No manual host
change was made. The impact on traffic is an [open, deferred question](README.md#deferred-items).

The route observation above is from the initial single-pair run. These
checks demonstrate driver-managed preparation through full-node width on
one VM. They do not establish simultaneous multi-node behavior, concurrent
pod isolation, cross-provider exclusion, GPUDirect transfers, bandwidth or
KServe inference. Raw device and network evidence
remains private. See [test permissions](../permissions.md#composite-preparation-test).
