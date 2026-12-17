# R1 · Kimi-K3 manifest adaptation matrix

**Decision:** preserve the RHOAI 3.6 serving configuration. Replace the resource allocation and bind the site network on both roles. The [Janus pod test](r1-multus.md) demonstrated the shared-RDMA network path. SR-IOV is a separate design target, not a tested substitute. Neither result establishes Kimi inference.

## Inputs and evidence

- [Pinned platform manifest](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml), SHA-256 `ca1c4d32c24f5dd034981d0533c51af0df6d02c4e7bbee9ada60e14f840b8861`. Use this artifact, not the standalone vLLM recipe or an unrelated simulator result.
- [Hardware profile revision 3](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/hardware-profiles/nvidia-h200-sxm-8x-nvlink-roce-r1.yaml) calls for eight NVLink-connected H200 SXM GPUs per node and RoCE. Its notes distinguish paired allocation from shared RDMA. Treat the new binding as a reviewed substitution, not evidence of equivalent performance.
- Janus checks, 2026-12-17: `kimi-k3-f831ab66` reported the exact source URI and 2/2 copies available, both target nodes `NodeDownloaded`. The controller-wide pipeline preset exists. After temporary test cleanup, [eight persistent RoCE NADs](r1-multus.md#persistent-janus-attachments--17-december-2026) were provisioned in `kimi-k3`. Recheck these conditions and project-local overrides at deployment time.

## Field ownership

`R` means **each** of `spec.template` (leader) and `spec.worker` (worker). `C` means `R.containers[name=main]`. Match named entries rather than array positions. Reject duplicates and unexpected source changes rather than silently resolving them. Preserve fields outside the approved substitution list.

| Field | Reference | Adapter decision |
|---|---|---|
| `apiVersion`, `kind` | `serving.kserve.io/v1alpha2`, `LLMInferenceService` | Preserve. Require the target API and compatible controller. |
| `metadata.name`, `metadata.namespace` | `kimi-k3-vllm-h200-pp2-tp8`, namespace omitted | Bind the requested name and authorized project. Never replace an existing service implicitly. |
| `metadata.annotations["k8s.v1.cni.cncf.io/networks"]` | Absent | Add one approved Multus selection list for both roles. Do not also set `spec.annotations` or add metadata to PodSpecs. Verify propagation on both admitted pods. |
| `spec.model.name`, `spec.model.uri` | `/models/Kimi-K3`, `hf://moonshotai/Kimi-K3:f831ab66814297da540d832a5235f8e904f29d06` | Preserve both. Check cache access by the assigned user on both nodes. |
| `spec.storageInitializer`, `spec.baseRefs` | Absent | Keep absent. Allow controller cache volume injection and pipeline preset resolution. Do not create a controller-wide preset as a side effect. |
| `spec.replicas`, `spec.parallelism.pipeline`, `spec.parallelism.tensor` | 1, 2, 8 | Preserve one two-node group, not two replicas. Require eight dedicated GPUs per pod on distinct nodes. |
| `spec.router.gateway`, `spec.router.route` | Both `{}` | Preserve the platform gateway and route. |
| `R.nodeSelector` | Absent | Bind the same approved selector on both roles. Verify every selected node supports the binding. |
| `R.serviceAccountName`, `R.securityContext.runAsNonRoot` | `default`, `true` | Preserve. Check image pull and project policy. Do not add a fixed UID, host networking or privileged access. |
| `R.volumes[name=dshm]`, `C.volumeMounts[name=dshm]` | Memory-backed `emptyDir`, `16Gi`, `/dev/shm` | Preserve mount and size. Model storage is separate. |
| `C.name`, `C.image` | `main`, RHAII CUDA image digest `6685c883…` | Preserve the exact digest in both roles, including when using an approved mirror. |
| `C.command`, `C.args` | Absent | Leave launch and rendezvous to the [PP preset](r2-kserve.md). Verify ranks 0/1, two nodes and headless worker at runtime. |
| `C.resources.requests.cpu`, `.requests.memory`, `.limits.memory` | `32`, `512Gi`, `512Gi` | Preserve per pod. No CPU limit in the source. |
| `C.resources.{requests,limits}["composite.dra.io/gpu-nic-pair"]` | `8` in both maps | Remove both entries from both roles when substituting. Do not retain an implicit composite request or claim. |
| `C.resources.{requests,limits}["nvidia.com/gpu"]` | Absent | Add `8` per role for standard GPU bindings. Never add it alongside a composite GPU allocation. |
| `C.resources` network keys and `R.resourceClaims` | No separate network resource | Apply the approved per-role allocation below. No DRA claims in either standard device-plugin case. |
| `C.env[VLLM_ADDITIONAL_ARGS]` | 14 shared flags, worker adds `--port 8000` | Preserve role-specific strings. See [argument review](r4-arguments.md); never merge ConfigIQ defaults into this path. |
| `C.env[NCCL_IB_GID_INDEX]`, `NCCL_DMABUF_ENABLE`, `NCCL_DEBUG` | `3`, `0`, `INFO` | Preserve. Index 3 matched all 16 Janus test endpoints. Recheck on VFs. Do not infer an HCA pin from the hardware profile notes. |
| `C.env[VLLM_USE_RUST_FRONTEND]`, `VLLM_USE_V2_MODEL_RUNNER` | `0`, `1` | Preserve the runtime switches. |
| `C.env[HF_HOME, HOME, XDG_CACHE_HOME, HF_MODULES_CACHE, TIKTOKEN_CACHE_DIR]` | Platform cache and temporary directories | Preserve exact paths. Do not inject download credentials into serving containers. |
| `C.readinessProbe.timeoutSeconds`, `C.startupProbe.{failureThreshold,periodSeconds}` | Leader only: 7200, 1440, 10 | Preserve the leader overrides and absence on the worker. Check the merged probe handlers. |

## Network allocation per serving container

An administrator approves the **specific** port set, allocation unit, quantities, NADs, writer and revision. Start with one VF per participating physical port for SR-IOV unless the site explicitly requires more. Never infer VF demand from GPU count or total VFs. Numbers below assume two identical pods, one per node.

| Binding | Effective network request per pod | NAD selections per pod | Two-pod total | Disposition |
|---|---|---:|---|---|
| Janus shared RDMA | `nvidia.com/roce: 1` | 8 | 2 shares | Tested with networking pods. The share exposes verbs devices; host-device moves the NICs, so require exclusive access to the eight ports. |
| SR-IOV, eight dedicated PF pools | Eight resource keys × 1 VF | 8 | 16 VFs | Preferred SR-IOV example. Verify each pool maps to the intended port. |
| SR-IOV, aggregate pool | One key × 8 VFs | 8 | 16 VFs | Block if the allocator cannot prove coverage of all eight required ports. |
| SR-IOV, eight VFs per port | Eight keys × 8 VFs, or an exact full-set pool × 64 | 64 | 128 VFs | Only by explicit policy. Verify per-port capacity, 64 VF attachments per pod and runtime support independently. |

NAD selections are not necessarily distinct NAD objects. For each VF, resolve the NAD to its resource pool and a unique pod interface. Count selections by resource key and target container. Use either manifest-owned matching requests and limits or verified admission injection for that key, never both. Reject missing, extra or duplicated allocations. A shared slot is not a VF; do not inject one share per Janus NAD.

For Janus, eight approved project NADs must map `rail0`…`rail7` to the [tested PCI addresses, DHCP and SBR gateways](r1-multus.md). The installer and network setup are site prerequisites. The adapter does not install binaries, provision VFs or recreate temporary test NADs.

## Acceptance and refusal cases

1. **Offline review:** diff both roles against the pinned source. Allow only name/project, approved placement, network selection and resource substitutions for this case. The Janus result totals 16 GPUs, 2 shared units, 16 attachments, 64 requested CPU cores and 1024 GiB requested container memory. No residual composite keys.
2. **Refuse incomplete bindings:** missing NADs, uncertain pool distribution or unknown injection ownership must return a specific reason without a deployable artifact. A missing site binding is not a sizing failure.
3. **Preserve intent:** changed parallelism, GPU layout or required serving flags constitute a different configuration. Offer intent-only sizing where supported. The reviewed ConfigIQ renderer cannot produce this PP2 layout.
4. **Before live review:** verify profile approval, exclusive port availability, cache readability, controller preset, and teardown expectations. Account for the observed NetworkManager profile and route metric changes. Do not count the host-buffer test as GPUDirect evidence.
5. **Live gate:** the dashboard submits as the caller. Verify the actual admitted leader and worker, resource counts, all attachments, GIDs, cache mounts, launch arguments, readiness and a successful Kimi response. Record the binding revision and actual transport. A successful dry-run alone is insufficient.
