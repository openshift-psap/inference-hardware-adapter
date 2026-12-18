# Shared hardware inventory adapter · Inference Playbooks and ConfigIQ

17 December 2026 · Proposed design. **One cluster-aware deployment path, two ways to choose the configuration.** The first use case is [Kimi-K3 on two H200 nodes](phase-0-multi-node-manifests.md). The December 16 Janus inventory below predates the [December 17 network validation and persistent NADs](research/README.md).

## User journey

Start with a model and the user's intent. As soon as Playbooks determines there is no suitable recipe, hand off to ConfigIQ without requiring recipe selection. When a matching recipe exists, offer Quick deploy and customization. A compatible 64-GPU recipe can be a quick deployment; a single-GPU request with new latency targets can require sizing.

| User choice or match result | Action |
|---|---|
| **Quick deploy** · requirements satisfied | Select a compatible class, collect missing site choices, adapt the pinned platform manifest, review and confirm. No simulation required. |
| Matching capabilities but lower network speed | Warn that recipe performance may differ. Keep Quick deploy available and prompt the user to explore ConfigIQ. |
| Spare nodes or unused ports | Keep the recipe footprint. Spare capacity alone does not trigger sizing. |
| Untested workload, insufficient recipe SLO, or no matching per-node layout | Offer ConfigIQ with the user's intent. For [two isolated four-GPU domains](hardware-inventory-contract.md#recipe-fit-and-nvlink-domains), evaluate two TP4 replicas rather than assuming TP8. |
| **Size with ConfigIQ** · no suitable recipe, or the user chooses customization | Pass only model identity and explicit user intent. Prompt for service-level objectives (SLOs) before sizing. Use the evaluated configuration and supported renderer, then the same site binding and review. |
| Missing evidence, permission, storage or network binding | Explain the specific blocker. Do not claim incompatibility from missing evidence or assume the simulator can resolve a cluster access problem. |
| Unsupported target | Offer an alternative recipe or supported sizing path. Never fabricate support, publish a partial manifest or silently fall back. |

Reasons to customize include a different GPU type or count, node layout, concurrency, request rate, token distribution, context window, TTFT/ITL or throughput target, cost goal, runtime, quantization, parallelism, router policy, fabric or aggregate versus prefill/decode serving. Offer only capabilities supported by the selected backend and simulator.

```mermaid
flowchart TD
  IPB["Playbooks: model and intent"] --> Lookup{"Suitable recipe?"}
  Lookup -->|No| IQ["ConfigIQ: ask for SLOs and size"]
  Lookup -->|Yes| Match["Compare recipe with approved classes"]
  Static["Phase 0: static inputs"] --> Adapter["Inventory adapter"]
  RHAII["RHAII: observations and declarations"] --> Adapter
  K8s["Site policy and Kubernetes resources"] --> Adapter
  Adapter --> Match
  Match -->|Compatible| Quick["Quick deploy: preserve platform manifest"]
  Match -->|Customize or known mismatch| IQ
  Match -->|Incomplete evidence| Block["Report the reason"]
  Quick --> Bind["Shared site binding and manifest diff"]
  IQ -->|Supported evaluated output| Bind
  Adapter --> Bind
  Bind --> Review["Dashboard review and confirmation as caller"]
  Review --> Native["Native RHOAI lifecycle"]
```

## Responsibilities and data flow

1. **Playbooks** owns recipe identity, maturity, platform overrides, pinned artifacts and benchmark provenance. Use the platform-specific output of its renderer. A contributed recipe is not automatically qualified on every cluster.
2. **Inventory adapter** joins trusted class membership, hardware facts and private site bindings. It exposes the [approved catalog and compatibility results](hardware-inventory-contract.md#compatibility-results) without exposing raw topology. Compare per-role requirements jointly, never add overlapping device-plugin and DRA pools or promise free capacity.
3. **ConfigIQ handoff** uses the same minimal input with or without a recipe. For example, “serve Kimi-K3 for interactive chat” transfers the model and use case. ConfigIQ asks for targets such as concurrency, TTFT and inter-token latency. Do not inherit benchmark values as targets, or import recipe flags, hardware, parallelism, credentials or the site profile. Resolve authorized classes separately. A versioned recipe reference is a future convenience, never required. Keep published measurements distinct from simulation estimates.
4. **Shared deployment adapter** applies a bounded set of site substitutions on either path. Preserve model identity, runtime digest (or verified mirror), flags, precision, role layout, GPU counts, CPU/memory requirements and routing semantics. Bind namespace, name, approved selector, equivalent storage, secret references, tolerations, resource keys, claims and network attachments. Show every change. Require explicit equivalence for resource or transport substitutions; no arbitrary YAML patching. ConfigIQ sizing math stays in AISimulators.
5. **Dashboard** owns Kubernetes server-side dry-run, confirmation, creation and status using the signed-in user's RBAC. Recheck caller permissions and selected class at review and submit. Bind confirmation to the exact adapted object and input revisions. Changed inputs require fresh review. Keep credentials outside the iframe and hosted services. Show creation separately from readiness, then list only verified originating deployments with status and native links. Editing, scaling, redeployment and deletion belong to RHOAI.

### Access and portability

Initially, all authorized dashboard users can see all administrator-approved, sanitized hardware classes and their selectors. No Node LIST permission is required to browse that catalog. Visibility grants no permission to consume resources or deploy. Raw reports, private profiles and approval rights remain restricted. Later, an optional RHOAI integration can narrow visibility using HardwareProfiles and project permissions.

The library must work independently of RHOAI on Kubernetes and OpenShift. A caller can supply static documents without a dashboard or AI operator. A future RHAII Cluster Validation integration may reuse the library or expose compatible capabilities through its API. Platform-specific rendering still requires a compatible target.

### Serving configuration ownership

Quick deploy preserves the pinned Playbooks recipe without consulting ConfigIQ. Customization uses ConfigIQ's independently evaluated configuration. The adapter checks the selected artifact against the cluster and applies approved site bindings. Neither path requires comparing or merging serving arguments across sources.

**Deferred to ConfigIQ:** how to supply model-specific functional arguments such as tool-call and reasoning parsers. The [R4 comparison](research/r4-reconciliation.md) is background research, not an adapter acceptance gate.

## Packaging and approval

Start with a core library, a CLI and an optional REST wrapper. The adapter checks inputs, matches classes and returns reasons, warnings and, for a supported binding, the adapted object and diff. No adapter deploy command or submission endpoint. Keep Kubernetes reads, authentication, publication and submission outside the core. A future operator can reconcile inventory through the same library without taking ownership of workload deployment.

Initially the site administrator authors and approves the exact resource mapping. **Before release**, discovery must propose mappings for administrator review. Only an approved revision may be used; changes require renewed approval. Neither discovery nor a successful test implicitly authorizes a mapping.

## Delivery phases

| Phase | Deliverable | Exit condition |
|---|---|---|
| **0 · Live Janus proof** | [Kimi-K3 PP2 × TP8](phase-0-multi-node-manifests.md) with a static catalog and administrator-defined whole-node shared RDMA binding | Review the diff, deploy one two-node group, observe readiness and obtain a successful inference response. |
| **1 · Passive discovery** | RHAII collects GPU, NIC, CPU, NUMA, PCIe, NVLink and GPUDirect evidence without benchmarks | Compare Janus guest-visible evidence with a bare-metal snapshot. Preserve unknowns and provenance without requiring DRA or LLDP. |
| **2 · Classification and publication** | RHAII and administrators classify homogeneous groups; adapter proposes resource mappings for administrator approval | Verify revision-bound approval, labels, declarations, timestamped report, provider parity, revocation and reruns. Same catalog as Phase 0. |
| **3 · Integrated deployment** | Playbooks Quick deploy and ConfigIQ customization share matching, binding, review and submission | Demonstrate both routes as a restricted user, including stale selections, native handoff and unsupported shapes. Qualify wide-EP and P/D independently. |
| **4 · Optional active validation** | RHAII RDMA ping mesh and GPU-buffer transfer checks | Distinguish declared from verified evidence. No collective or latency benchmarks. Optional later `nixlbench` for KV transfer. |
| **5 · Optional placement optimization** | Topograph IB discovery; evaluate administrator-defined IB/RoCE paths and scheduler integration | Correlate HCA ports and rails before optimizing placement. Never relax all-to-all eligibility. |

Phases 1–2 can develop against fixtures in parallel. Phases 4–5 are not prerequisite services. Phase 0 is the adapter repository transfer milestone, not full release qualification.

### Phase 1 ownership

Develop passive discovery on the [RHAII validation fork](https://github.com/thameem-abbas/rhaii-cluster-validation/tree/feat/passive-hardware-inventory), starting from [upstream 76d83b7](https://github.com/opendatahub-io/rhaii-cluster-validation/commit/76d83b75f5e7c13c0a74e2979011cba9df4c0a13). The adapter consumes snapshots rather than implementing a second collector. Record the fork revision used for each result. Seek upstream maintainer acceptance independently; distinguish fork capabilities from features available in a released validator.

### First-release scope

| Area | Required coverage |
|---|---|
| Serving layouts | Single-node aggregate including non-RDMA, multi-node pipeline parallelism, multi-node data parallelism and wide expert parallelism. Qualify prefill/decode separately when supported. |
| Resource mappings | Standard GPU resources alone, with whole-node shared RDMA, or with per-port SR-IOV/Multus. The only first-round paired strategy is the existing `composite.dra.io/gpu-nic-pair` resource. Independent GPU and NIC DRA configuration is deferred. |
| Fabrics | Both RoCE and InfiniBand. Run the broad distributed matrix on RoCE and a minimal representative subset on IB. Record tested combinations individually rather than implying every layout works on both. |
| Accelerators | NVIDIA first. Other vendors are deferred. |

**Proposed minimum IB check:** a cluster owner with access runs one two-node pipeline-parallel deployment using an approved IB binding. Record manifest changes, actual IB device exposure on both roles, evidence the runtime selected IB, readiness and a successful inference response. A dry-run or a response over TCP alone does not demonstrate IB. Keep IB qualification pending until the owner supplies evidence. This does not require a bandwidth benchmark or block the Phase 0 transfer.

## Hardware policy and evidence

**Output for ConfigIQ: node type and a Kubernetes `nodeSelector` only.** RHAII or an administrator classifies eligible nodes. ConfigIQ consumes approved selector choices, not hardware reports, topology graphs, benchmark results, raw device identities or placement scores. Resource requests and attachments are a separate deployment contract. A selector indicates eligibility, not free capacity or guaranteed scheduling.

**Permanent eligibility rule:** every participating port on every node must reach every participating port on every other node in the same homogeneous IB or RoCE pool, in both directions. An administrator attests this initially. Optional validation changes the evidence, never the requirement. A known failed pair disqualifies the pool until corrected and reassessed. Separate isolated rails do not satisfy this rule. See the [v1alpha1 schema and label matrix](hardware-inventory-contract.md).

| Item | Initial requirement | Later or excluded |
|---|---|---|
| GPUDirect RDMA | Passive assessment of expected support, or explicit administrator declaration. Preserve the assessment independently of the declaration. | Optional GPU-buffer transfer test; never label a passive result as measured. |
| NIC reachability | Mandatory all-to-all within the pool, initially administrator-declared. | Reuse [RHAII PingMeshJob](https://github.com/opendatahub-io/rhaii-cluster-validation/blob/76d83b7/pkg/checks/rdma/pingmesh_job.go) for optional IB/RoCE endpoint testing with `ibv_rc_pingpong`. Confirm actual port coverage. ICMP alone is insufficient. |
| GPU connectivity | Trust an observed all-pairs NVLink/NVSwitch topology for the participating GPUs. Missing or partial topology stays unknown for that criterion. | No collective performance or latency benchmark required. |
| KV transfer | No initial validation requirement. | Optional `nixlbench` for P/D later. |
| Freshness | Timestamp each run and every retained record. Administrator reruns validation after a cluster change before relying on the classification again. | No TTL, automatic invalidation controller or continuous probing. |

### Passive GPUDirect RDMA assessment

Reuse the [GPU driver check](https://github.com/opendatahub-io/rhaii-cluster-validation/blob/76d83b7/pkg/checks/gpu/driver.go) and local topology discovery. Add read-only checks of GPU Operator ClusterPolicy or NVIDIA Driver configuration versus running driver and kernel modules, RDMA device bindings, and PCIe ACS redirection along relevant GPU–NIC paths. Unobservable physical ACS on VMs is unknown. ACS redirection is a diagnostic signal, not a universal failure rule.

**Project support policy: DMA-BUF requires MOFED.** An inbox-only stack is unsupported even if technically capable. Unknown MOFED status is not a pass. Evaluate legacy `nvidia_peermem` separately with compatible OFED. Check loaded modules such as `mlx5_core`, `mlx5_ib` and `ib_uverbs` as applicable; these alone do not establish driver provenance. Policy intent is not evidence that modules loaded.

Record `expected`, `unsupported` or `unknown` with reasons. An explicit `gpudirectRDMA: true` can declare capability where passive evidence is incomplete. It does not waive the MOFED requirement or override a known failure. Never turn a declaration into a passed test.

### Publication proposal

Use the [label matrix, report and catalog](hardware-inventory-contract.md). Keep the detailed report in one central ConfigMap. Defer sharding until a real deployment requires it. Publication is an administrative write, separate from read-only collection.

## What decisions does inventory support?

| Decision | Minimum evidence | What remains a separate check |
|---|---|---|
| Size a worker | Accelerator type, partition/sharing mode, per-device memory, supported runtime | A recommendation does not reserve hardware. |
| Fit a worker on a node | Same-node GPU count, CPU, memory, eligible resources, placement rules; GPU interconnect if the recipe assumes it | Allocatable is not free. NUMA distance, NVLink peers, active links and process binding require direct evidence. |
| Run independent single-node replicas | Repeat local fit, ingress/router reachability | Do not require a backend RDMA fabric just because replicas span hosts. |
| Shard a worker or use wide expert parallelism | Rank layout, per-pod GPU and NIC exposure, local affinity, common transport and reachable rails between communicating ranks | Same PCIe root does not prove GPUDirect RDMA or collective performance. |
| Split prefill and decode | Fit both roles concurrently; identify each role's actual endpoints and KV transport | Verify KV transfer separately from collectives, including when each worker individually fits one node. |

## Sources, in order of availability

Baseline means use what is already published. An absent API, denied read, stale record, successful empty list and conflicting evidence are different states. None justifies inventing a mapping.

| Fact | Regular cluster, without DRA | Additional sources where available |
|---|---|---|
| Node envelope and eligibility | Node UID, readiness, cordon, taints, labels, capacity and allocatable; pod requests, quotas and profile selectors for policy | NodeResourceTopology for NUMA-local resources when published. A HardwareProfile expresses intent, not installed hardware. |
| GPU identity and shape | GPU Feature Discovery labels, device plugin resource keys, MIG and sharing policy, NFD PCI inventory | NVIDIA ResourceSlices; existing NVML/DCGM inventory for UUID, PCI address, memory, NVLink/NVSwitch peers and status. Distinguish physical GPU, partition and advertised share. |
| CPU and memory affinity | NFD NodeFeature CPU topology, NUMA counts; Node CPU/memory | Existing hwloc or sysfs report: NUMA CPU lists, memory per domain, distances, PCI device `numa_node`, CPU affinity. Unknown NUMA (`-1`) is not NUMA 0. |
| NICs and ports | NFD PCI and network device instances, SR-IOV node state, NMState NodeNetworkState if installed | Existing host report joining PCI address, PF/VF, netdev, HCA/port, link layer, rate, state, MTU, NUMA and GID or P_Key; `dra.net` slices where present. NFD alone may not join PCI devices to interfaces. |
| Pod attachment and resource semantics | Network operator and device plugin configuration, SR-IOV policies, NetworkAttachmentDefinitions (NADs), CNI chain, IPAM, VLAN, routing, host networking, pod requests and Multus network status | DeviceClasses and allocated ResourceClaims for DRA. Verify actual in-pod exposure separately. A shared RDMA unit is not an exclusive port or VF. |
| GPU ↔ NIC ↔ CPU locality | Existing administrator-published `nvidia-smi topo -m`, hwloc or PCI/sysfs snapshot; preserve ties and unknowns | Independent GPU and NIC slices joined by node and PCI root, optional Topograph `NodeNICTopology`, optional composite pairs as a comparison. Root equality is coarser than a PCI path. |
| Inter-node fabric | Administrator-defined rail/fabric membership and network policy, switch controller or cloud inventory. For IB: subnet, partition and active port. For RoCE: IP reachability, MTU, GID and fabric policy. | LLDP switch/port, Topograph hierarchy, subnet manager or fabric telemetry. A zone, subnet name or link rate alone does not prove path quality. |
| Proven readiness | Existing timestamped directional measurements with endpoints, transport, host/GPU buffer, workload size, units and versions | RHAII or operator-published results. No active tests during discovery. Mark unmeasured paths unknown. |

**Shared representation:** keep a private, source-attributed graph of node → NUMA/CPU set → PCI devices → ports → networks, with separate GPU peer, GPU–NIC locality, allocation, fabric and measurement edges. Record source revision, observation time, freshness and scope (guest, physical host, pod or measured path). Key devices by cluster + current Node UID + PCI domain:bus:device.function, checking GPU UUID and port identity where available. Names are aliases. Do not join stale slices after node replacement or double-count devices across sources. Expose only caller-authorized summaries to consumers; raw inventory stays cluster-local.

## Provider-neutral network contract

Use one optional Kubernetes DRA reader and small driver-specific attribute decoders. Keep the inventory interface independent of DRA. A provider contributes observations, not a replacement for the entire node record. Distinguish the NIC/port, the schedulable unit and the network attachment. A VF, a PF, a shared RDMA slot and a composite allocation are different objects even when they reference one physical port.

| Provider | Mapping to the shared model |
|---|---|
| Standard device plugins and operators | Node resource pools plus NFD, operator policy, PF/VF state and NAD evidence. Pools can exist without a verified mapping to an individual port. |
| `dra.net` | Decode advertised network interfaces, RDMA flag, state, MTU, NUMA and PCI identity where available. A netdev is not necessarily a dedicated VF. |
| `sriovnetwork.k8snetworkplumbingwg.io` | Decode advertised VFs from [dra-driver-sriov](https://github.com/k8snetworkplumbingwg/dra-driver-sriov/blob/c8259e28247d3f3783c324a11a15d63c3b2d785b/pkg/consts/consts.go). Map `pciAddress`, `pfPciAddress`, `PFName`, `vfID`, `linkType`, `rdmaCapable` and `dra.net/numaNode` when present. `pfDeviceID` describes the device model, not PF identity. Preserve separate VFs on the same PF. |
| Composite DRA | Optional pair evidence referencing existing devices. Never count the pair as another GPU or port. |
| Unknown DRA driver | Preserve standard identity and locality fields if present. Leave device type, RDMA, attachment and sharing unknown unless supported by evidence. |

For DRA, use `spec.driver` to select the decoder, **not** attribute prefixes or DeviceClass names. Expand unqualified keys in the driver's domain. Prefer `resource.kubernetes.io/pciBusID` and `resource.kubernetes.io/pcieRoot` where present; flag conflicting aliases. Read only complete current pools, key logical devices by driver/pool/device, and resolve node scope explicitly. Join claims by allocation identity, not by hardware count. A published device does not prove it is free, allocated or attached.

For [dra-driver-sriov modes](https://github.com/k8snetworkplumbingwg/dra-driver-sriov/blob/c8259e28247d3f3783c324a11a15d63c3b2d785b/README.md), distinguish `STANDALONE` from `MULTUS`. Inspect `SriovResourcePolicy` and `DeviceAttributes` for exposure intent, not physical totals. In Multus mode resolve advertised `k8s.cni.cncf.io/resourceName` and `deviceID` and any explicit NAD namespace/name against the actual attachment. Standalone devices remain discoverable but cannot by themselves satisfy the [mandatory Multus binding for RoCE](hardware-inventory-contract.md#compatibility-results). Verify observed claim and pod status separately.

**Parity checks:** run the same consumer against no DRA, dra.net alone, SR-IOV DRA alone (both modes), and overlapping sources. Include two VFs sharing a PF, unknown NUMA, incomplete pools and repeated PCI addresses on different nodes. Removing composite must not change physical counts. The SR-IOV mapping is source-reviewed, not yet observed on Janus.

## Janus: observed API snapshot

IBM Cloud KVM guests, OpenShift 4.22.22, Kubernetes 1.35.9. Two Ready, uncordoned GPU nodes of type `gx3d-160x1792x8h200`. Values below are **per GPU VM**.

| Source | Observation |
|---|---|
| Nodes, GFD, NFD | 160 vCPUs (159.5 allocatable), two guest sockets and two NUMA domains. Eight NVIDIA H200 GPUs, sharing none, MIG disabled. Eight Mellanox `15b3:101e` functions. NFD reports eight up interfaces at 200,000 Mb/s, MTU 9000. |
| Network configuration | OVN-Kubernetes cluster MTU 1400, Multus enabled. Only the default OVN NAD was visible. No SR-IOV network policies, networks or IB networks returned; SR-IOV node states supplied no interfaces. Only a CPU/memory HardwareProfile was visible. |
| NICClusterPolicy | Ready; shared RDMA plugin selects `15b3:101e` / `mlx5_core`, `rdmaHcaMax: 8`. Node advertises eight `nvidia.com/roce` units. The independent NIC count happens to match the configured share count. Do not add these counts or derive one from the other. |
| Independent slices | `gpu.nvidia.com`: eight GPU devices, 143771 Mi each. `dra.net`: eight RDMA Ethernet interfaces up, MTU 9000, four per guest NUMA domain. Interface names differ across guests (`net*` vs `enp*`). NFD rate rows match those names within each VM. |
| Optional cross-check | Eight distinct GPU roots and eight matching RDMA NIC roots per VM. All 16 composite pair rows across both VMs match the independent GPU and NIC PCI addresses and roots. This is guest-visible structural evidence, not authoritative host wiring or a measured best path. |
| Workload evidence | Four running pods across the cluster requested four GPUs each; none of those requested the shared RoCE resource, a DRA claim or a Multus attachment. Not evidence of successful RDMA. |

No Topograph NIC topology, NodeResourceTopology or NMState node-state CRDs were visible. No per-core affinity, independently reported GPU NUMA assignment, active GPU peer matrix, port-to-switch map, physical host topology, end-to-end MTU, measured bandwidth or working KV path established. The API checks did not inspect guest files or run commands inside pods.

## Intra-node decision: use RHAII Cluster Validation

Prefer [RHAII Cluster Validation](https://github.com/opendatahub-io/rhaii-cluster-validation/tree/76d83b75f5e7c13c0a74e2979011cba9df4c0a13) for detailed GPU–NIC–CPU observations. The team controls its feature priorities. Keep consumers provider-neutral: Kubernetes describes how devices are offered to workloads, RHAII describes local hardware, and optional fabric sources describe inter-node paths. If no RHAII report exists, retain independently supported facts and mark missing detail unknown.

| Priority | RHAII work | Acceptance |
|---|---|---|
| P0 | Separate passive inventory from validation jobs and bandwidth pairing. Reuse [topology discovery](https://github.com/opendatahub-io/rhaii-cluster-validation/blob/76d83b7/pkg/checks/rdma/topology.go). | A versioned snapshot records Node UID, observation time, guest/host scope and partial errors. Reading an existing report launches nothing. A new collector must not require exclusive allocation of every GPU or run benchmarks. |
| P0 | Preserve GPU UUID/BDF, PCI ancestry, NUMA and CPU lists; enumerate every HCA port, netdev, link layer, state, rate, MTU and available PF/VF relationships. | Unknown NUMA remains unknown. No dependency on LLDP, DRA or a configured NAD. Record unavailable device visibility explicitly. |
| P1 | Publish all GPU–NIC proximity candidates and ties, plus GPU peer connectivity where observable. | Keep raw evidence separate from diagnostic pair choices and measured bandwidth. Compare Janus and bare metal with optional DRA enrichments withheld, then added. |
| P2 | Correlate inventory with policy and actual allocations in the consuming layer. | Reconcile separate PF, VF, shared-slot and claim identities without assuming a deployment binding or granting new access. |

The existing [controller path](https://github.com/opendatahub-io/rhaii-cluster-validation/blob/76d83b7/pkg/controller/nodejobs.go) creates jobs; it is **not** a read-only inventory command. During initial discovery consume only existing records. The [topology check](https://github.com/opendatahub-io/rhaii-cluster-validation/blob/76d83b7/pkg/checks/rdma/topology.go) filters on port 1 and chooses diagnostic pairs. Those choices do not establish deployment mappings.

## Inter-node decision: Topograph for automatic InfiniBand discovery

Prefer Topograph's existing [InfiniBand provider](https://github.com/NVIDIA/topograph/blob/v1.3.0/docs/providers/infiniband.md). Use `infiniband-k8s` for OpenShift, including on bare-metal workers. It runs `ibnetdiscover` through broker pod exec to build the switch hierarchy. `infiniband-bm` uses `pdsh` for non-Kubernetes environments. NVLink domain collection is independent and optional. No custom IB provider is needed initially.

**First comparison:** look for existing `fabric.topograph.run/` Node labels, NFD NodeFeature/NodeFeatureGroup outputs or a saved `ibnetdiscover` capture for offline `infiniband-sim` replay. Live discovery requires broker access and may write outputs; it is outside the initial API-only checks. Resolve HCA host descriptions to current Node UIDs, reject ambiguous names, and verify whether the published output preserves each rail and HCA port before joining to RHAII. Leave unresolved ports unknown. A shared switch does not establish RDMA reachability or performance.

**Ethernet/RoCE:** Janus is a comparison for local discovery, not a test of InfiniBand auto-discovery. Use an existing fabric source such as NetQ or an authoritative inventory where available.

1. **Do not build a provider for local inventory first.** In [v1.3.0 NIC discovery](https://github.com/NVIDIA/topograph/blob/v1.3.0/docs/reference/nic-topology.md) the node-metadata plugin is independent of the graph provider and publishes only NICs with LLDP neighbors. A new graph provider alone cannot recover missing guest-local NIC rows. The [DRA provider](https://github.com/NVIDIA/topograph/blob/v1.3.0/docs/providers/dra.md) reads clique labels, not ResourceSlices.
2. **Local gap:** prioritize RHAII improvements above. Existing Topograph NIC records may corroborate local evidence but are not a prerequisite or a development target.
3. **Fabric gap:** if IBM Cloud or an administrator supplies verified per-instance switch paths, try the [HTTP provider](https://github.com/NVIDIA/topograph/blob/v1.3.0/docs/providers/http.md) first. Consider a new provider only for a real source that cannot fit existing interfaces. Without authoritative data, keep the physical graph unknown.

## Bare-metal replay plan

Choose two GPU workers on the same bare-metal fabric, preferably using standard GPU and network device plugins without composite DRA. Confirm alias, proxy and access first. Use only existing read access. Record timestamp, API availability and permission failures; do not install, launch, exec, debug, alter labels/RBAC or benchmark.

1. Read `clusterversion`, `nodes`, `crd`, `network.config.openshift.io/cluster` and `network.operator.openshift.io/cluster`. Verify physical hosting with infrastructure records; absence of a hypervisor label is insufficient.
2. Collect the **non-DRA baseline first**: NFD NodeFeatures, GPU and NIC policies, SR-IOV states/policies/networks, NMState, NADs, HardwareProfiles and selected resource/attachment fields from existing pods. Record GPU sharing, PF/VF pools, link types, speeds and MTUs. Avoid dumping unrelated pod data.
3. Read existing topology reports and optional CRs. Compare CPU lists, GPU peer links, PCI roots, NUMA, HCA/port and LLDP coverage. If available, separately compare ResourceSlices (complete current pool generation), claims and composite pairs. Prioritize a site already running `dra-driver-sriov` for VF validation; use sanitized fixtures if absent. Record missing joins and ambiguous ties rather than forcing one-to-one matches.
4. Compare **baseline / enriched / missing** for both environments. Check for shared vs dedicated resources, conflicting identifiers and whether any topology is available without LLDP. Use gaps to prioritize RHAII fields and decide whether an inter-node Topograph integration is warranted. Any host-level collection or active path qualification is a separate decision.
