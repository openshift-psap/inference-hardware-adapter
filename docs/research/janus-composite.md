# Janus · Live composite admission and preparation

**20 December 2026 · One pair passed on one H200 guest.** This follows
the [alpha 4 manifest replay](janus-helm.md#composite-target-replay).
The live check used a temporary Pod in `kimi-k3`, not a model deployment.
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

The administrator readback of the approved binding returned `unchanged`
with no blockers. This demonstrates one driver-managed allocation, not
eight-pair or multi-node behavior, cross-provider exclusion, GPUDirect
transfers, bandwidth or KServe inference. Raw device and network evidence
remains private. See [test permissions](../permissions.md#composite-preparation-test).
