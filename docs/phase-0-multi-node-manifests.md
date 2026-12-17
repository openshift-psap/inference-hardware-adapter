# Phase 0 · Kimi-K3 adapter design

**Design only.** The intended Phase 0 output is one reviewable KServe `LLMInferenceService` for a replica spanning two nodes, plus a diff against the original recipe. The [shared adapter](distributed-inference-inventory.md) should bind the site settings without requiring simulation or changing the recipe's serving behavior.

Reference: Inference Playbooks revision `71f55b0b5dbc51fface35740fcde21e7924fdc2f`, [Kimi-K3 recipe](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/recipe.yaml) and [RHOAI 3.6 manifest](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml). Use the platform artifact, not the generic vLLM image. The recipe is contributed; a matching hardware target is not proof of local qualification.

Assume correctly configured hardware, drivers, storage and network. Require all-to-all connectivity between participating ports across all distinct eligible nodes, permanently. DMA-BUF requires MOFED. Use the [v1alpha1 node type and selector](hardware-inventory-contract.md) as static inputs; no live inventory service, validation jobs, RHAII changes, DRA dependency, Topograph, placement optimization or bandwidth measurements.

## First fixture: Janus

| Input | Value and source |
|---|---|
| Eligible pool | Two GPU VMs, `node.kubernetes.io/instance-type: gx3d-160x1792x8h200` (Node labels). |
| Per node | Eight NVIDIA H200 GPUs via `nvidia.com/gpu`. Eight RDMA Ethernet interfaces. `nvidia.com/roce` is a shared resource with eight advertised units, not a device count to copy into pod requests. |
| Recipe | `kimi-k3-vllm-h200-pp2-tp8`, MXFP4, `guidellm-8k1k`, H200 SXM 8× NVLink/RoCE. One replica, TP8 × PP2. Leader and worker each request 32 CPUs, 512 GiB memory and eight `composite.dra.io/gpu-nic-pair` units. |
| Target | `serving.kserve.io/v1alpha2`. Janus exposes `spec.template`, `spec.worker`, `spec.parallelism.tensor` and `.pipeline`, the LeaderWorkerSet CRD and multi-node CUDA and pipeline worker templates. Verify actual controller/template expansion before claiming support. |
| Site choices | Project, service name, authorized selector, model access and verified resource binding. Preserve pinned checkpoint and image digest, leader/worker differences, gateway, probes, NCCL settings and runtime args. The source sets `NCCL_IB_GID_INDEX=3` and `NCCL_DMABUF_ENABLE=0`; do not assume a GID index is portable or enable DMA-BUF implicitly. |

## Adapter decision table

| Condition | Proposed outcome |
|---|---|
| Both nodes satisfy the reference profile and the composite resource is explicitly requestable | Quick deploy: retain the composite requests and limits on both roles, applying only approved site bindings. A ResourceSlice alone does not establish this request mechanism. |
| Equivalent non-composite site profile exists | Replace the composite allocation consistently on both roles with the explicit GPU and network bindings. Preserve exposure of the full required NIC set and resource semantics. No duplicate claims or admission writers. |
| Only GPU count and a shared RDMA pool are known | Return “network binding required.” Never translate eight composite pairs to eight shared RDMA units by counting interfaces. |
| User changes the throughput goal, runtime, hardware shape or workload | Offer Customize with ConfigIQ, carrying the original recipe as context. Only render a supported evaluated layout. |
| Controller behavior, checkpoint access or runtime compatibility is unresolved | Explain the missing evidence; do not treat simulation as proof of deployment compatibility. |

**Future offline acceptance:** compare the adapted object with the pinned platform artifact. Expect one two-node group, 16 GPUs total, the same selector on both roles, preserved worker-specific arguments and no change outside the approved site fields. No manifest generation, admission request or deployment is part of this design review.

**Next cases:** expand from one verified shape to wide-EP and separate prefill/decode layouts individually. Keep hardware classification, connectivity validation and topology-aware placement independent of manifest generation.
