# Phase 0 · Kimi-K3 adapter design

**[Live validation passed](research/phase-0-janus.md)** for the manually adapted two-node Kimi-K3 service. The [shared adapter](distributed-inference-inventory.md) remains a design proposal.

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

See the [field-by-field adaptation matrix](research/r1-adaptation-matrix.md) for both roles, the shared-RDMA and SR-IOV quantity rules, and refusal cases.

**RoCE requires Multus NADs for both leader and worker**, including the composite path. Preserve a reference manifest only when the site supplies all required attachments, directly or through verified admission. [R1 pod checks](research/r1-multus.md) passed all 128 directed host-buffer paths with eight NADs and one shared unit per pod. Review the NetworkManager teardown differences before repeating. The deployment matrix can now use these results alongside [R2 KServe](research/r2-kserve.md), [R3 site prerequisites](research/r3-janus.md) and [R4 arguments](research/r4-arguments.md).

| Condition | Proposed outcome |
|---|---|
| Both nodes satisfy the reference profile and the composite resource is explicitly requestable | Quick deploy: retain the composite requests and limits on both roles, applying only approved site bindings. A ResourceSlice alone does not establish this request mechanism. |
| Administrator-approved standard GPU + shared RDMA profile | Phase 0 target. Replace composite requests and limits on both roles with eight dedicated `nvidia.com/gpu` devices per pod and the site-approved `nvidia.com/roce` quantity. No duplicate claims or admission writers. |
| Standard GPU + SR-IOV/Multus profile | Use the [per-role VF allocation rules](hardware-inventory-contract.md#shared-rdma-versus-sr-iov), not the Janus share count. Require the selected port coverage and matching NAD selections on both roles. Separate qualification from the Janus shared-RDMA test. |
| Only GPU count and a shared RDMA pool are known | Return “network binding required.” Never translate eight composite pairs to eight shared RDMA units by counting interfaces. |
| No suitable recipe or user requests customization | Hand off model and intent immediately. ConfigIQ asks for SLOs. Only render a supported evaluated layout. |
| Controller behavior, checkpoint access or runtime compatibility is unresolved | Explain the missing evidence; do not treat simulation as proof of deployment compatibility. |

## Phase 0 exit criteria

1. Record the administrator's mapping revision, RDMA units per pod, exposure mechanism and required NIC set. The platform cannot guarantee per-GPU NIC alignment with shared RDMA. Require one pod per node consuming all eight dedicated GPUs, with all participating NICs accessible to the runtime. Reject partial-node substitutions. Whole-node GPU use does not imply exclusive NIC ownership.
2. Review the diff against the composite reference. Preserve one replica, TP8 × PP2, identical selectors on both roles and worker-specific arguments. Confirm no residual composite allocation. Exercise the missing-binding refusal separately.
3. In a separately authorized live run, verify admission, leader and worker on distinct Janus nodes, 16 GPUs total, required NIC exposure on both pods and Ready status. Send an inference request and record a successful model response with the tested revisions. Record blockers rather than treating missing capacity as success.
4. Report functional inference separately from benchmark equivalence, transport performance or guaranteed GPU–NIC pairing. None of those claims follows from a successful response.

**Next cases:** expand from one verified shape to wide-EP and separate prefill/decode layouts individually. Keep hardware classification, connectivity validation and topology-aware placement independent of manifest generation.
