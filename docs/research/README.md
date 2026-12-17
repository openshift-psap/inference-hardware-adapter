# Adapter working notes · 17 December 2026

**Phase 0 live inference passed.** The [adapted Kimi-K3 manifest](../../fixtures/kimi-k3/rhoai-3.6/README.md) reached Ready in 24m 43s and returned HTTP 200 with the expected answer. See the [live run record](phase-0-janus.md) for NCCL transport, startup timing and TLS limitations.

## Janus handoff

| Item | Evidence and limits |
|---|---|
| Platform | RHOAI 3.6 target, two eight-H200 VMs. The pipeline preset is installed. The exact Kimi-K3 checkpoint reported 2/2 downloaded copies. Recheck launch behavior and access under the serving UID. |
| Node prerequisites | [SBR v1.10.0 installer](https://github.com/thameem-abbas/toolbox/tree/main/openshift/networking/sbr) added `sbr-v110` alongside managed `sbr` on both nodes. The installer was temporary; replacement nodes need verification and installation. |
| Network test | [R1 evidence](r1-multus.md): eight temporary Multus host-device attachments per pod, DHCP, SBR tables 100–107, MTU 9000 and RoCEv2 GID 3. Both directions passed 8 same-subnet and 56 cross-subnet pairs each. |
| Teardown | Both test pods and all temporary NADs were removed. IPv4 addresses, links and host default routes returned. NetworkManager changed 13/16 runtime profile UUIDs and all connected IPv4 route metrics. Review that behavior before repeating. |
| Persistent resources | [Eight NADs](r1-multus.md#persistent-janus-attachments--17-december-2026) in `kimi-k3`: `dhcp-host-device-port-1` through `-8`, mapped to `rail0` through `rail7`. Server dry-run and readback passed. These names were provisioned after the pod test. No resource injection annotations. |
| Resource ownership | For this binding each `main` container requests and limits eight dedicated GPUs and **one** shared `nvidia.com/roce` unit. The eight host-device moves require exclusive port access; the shared resource does not enforce it. |
| Portability | [SR-IOV policy](../hardware-inventory-contract.md#shared-rdma-versus-sr-iov): administrator approves units per resource per role. Start with one VF per participating physical port. Eight VFs from an aggregate pool do not guarantee eight-port coverage. No SR-IOV live result yet. |

## Research and decisions

| Track | Status | Next dependency |
|---|---|---|
| R1 · [Adaptation matrix](r1-adaptation-matrix.md) | Manual shared-RDMA adaptation served inference with NCCL GDRDMA channels | SR-IOV remains a separate qualification. |
| R2 · [KServe](r2-kserve.md) | Both roles scheduled on separate nodes with expected image, resources, environment and eight attachments each | Duplicate port warning did not block this runtime. |
| R3 · [Janus baseline](r3-janus.md) | Historical pre-provisioning snapshot | Use R1 for current NAD status. |
| R4 · [Argument ownership](r4-arguments.md) and [comparison](r4-reconciliation.md) | Adapter scope settled | No cross-source argument reconciliation. Model-specific parser selection is deferred to ConfigIQ and does not block adapter work. |
| R5 · [Passive inventory](r5-passive-inventory.md) | Design review complete; fork and upstream at `76d83b7` | Propose a separate opt-in snapshot path without GPU reservations or benchmarks. VM and bare-metal comparison pending. |
| R6 · [Resource providers](r6-resource-providers.md) | Design investigation complete | Review allocation versus attachment evidence and provider fixtures. |
| R7 · [Hardware classification](r7-hardware-classification.md) | Design investigation complete | Resolve nominal versus observed H200 memory and incomplete reference NIC specifications. |
| R8 · API specification | Next: design review using R1–R7 | Reconcile the draft schema with the [contract](../hardware-inventory-contract.md) before implementation. |

## Before the next live run

1. Confirm the [Phase 0](../phase-0-multi-node-manifests.md) site binding, project, maintenance window, idle GPUs and exclusive ports. Check both nodes still match the tested PCI, DHCP and SBR configuration.
2. Review the pinned manifest diff for **both** roles: one replica, PP2 × TP8, no composite keys, one writer for each resource, identical approved placement and all eight attachments. Verify how the pinned runtime parses the worker's `--port 8000` from both the PP preset and `VLLM_ADDITIONAL_ARGS` before accepting the launch.
3. Separately authorize the live run. Verify admission, placement on distinct nodes, effective resource and network assignments, actual transport, readiness and inference. Record teardown and any host drift. Host-buffer connectivity does not prove GPUDirect or performance.
