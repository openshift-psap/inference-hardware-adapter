# Adapter working notes

**Last reviewed: 21 December 2026.** See the [architecture map](../architecture-map.md) for the flows and [roadmap](../architecture-map.md#5-roadmap) for the work order.

## Current handoff

- **Composite DRA:** We use the driver extensively in the lab because a single resource request covers GPU and NIC pairing. Keep it as a test and adaptation path, separate from native claim templates. Janus results and site approval do not imply product support from RHOAI or OpenShift.

- **[Approval policy](../enablement.md#approval-policy):** Local tests cover rolling network discovery, retention of separately approved GPU access after NAD drift, stale reviews, composite migration and rollback, and a captured Alpha 5 approval digest. Next rehearse the [reader upgrade and class ID change](../shared-inventory.md#upgrading-from-alpha-5) before altering a live pool. Janus still runs the earlier code. Native claim rendering and IB publication remain pending.

- **Image publication:** The [transfer run](https://github.com/openshift-psap/inference-hardware-adapter/actions/runs/50716464073) linked both [packages](../publishing.md) to this repository. Anonymous manifest checks under `ghcr.io/openshift-psap` matched the Alpha 5 and RHAII checkpoint digests. Janus revision 5 uses the Alpha 5 chart with build `4a1a142` for the suspended refresh template. CPU-only pods read the approved catalog and ran the collector help command. All three inventory documents retained their UIDs and contents. No new hardware collection or refresh ran.

- **Recommendation decision:** use [approved structural capacity](../hardware-inventory-contract.md#placement-boundary), never the currently free GPU subset. [Alpha 5](../publishing.md#alpha-5--20-december-2026) adds [capability export and offline matching](../shared-inventory.md#export-capabilities-for-offline-matching). A restricted Janus reviewer exported the approved class with the zone label. All 19 offline entry results and placement pins matched live zone-constrained screening. Tests replayed the file after removing the simulated cluster state. `SharedInventory.match` remains the live comparison path; rendering rechecks current approval.

- **ConfigIQ Recipes:** Janus plugin revision 8 uses the organization-hosted Alpha 5 image from [draft #437](https://github.com/redhat-performance/configiq/pull/437). Dashboard assets matched the build. The proxy returned five model cards by default and seven with older targets enabled. Live review rendered an edited GLM service name without creating a workload. Interactive browser and end-to-end inference checks remain separate.

- **Required node affinity:** The local [placement resolver](../shared-inventory.md#narrow-placement) supports all six label operators, AND within terms and OR across terms, with at most 256 combined terms per role. The Janus v1alpha2 schema exposes required affinity on both templates. Read-only reviewer matching and pinned Kimi-K3 replay with overlapping OR branches and separate role constraints retained the approved selector and one eligible node per role. Assigning both roles to one host returned `insufficient_nodes`. No workload was submitted. Carry the placement pin into dashboard review.

- **P0 placement:** [Approved selectors are the boundary](../hardware-inventory-contract.md#placement-boundary). The working-tree resolver ANDs recipe, common and role-specific terms. Read-only Janus checks with the reviewer identity preserved product/count/instance labels for a zone restriction. Kimi-K3 PP2 failed on one eligible host, passed with separate leader and worker hosts, and rejected an absent zone. Tests cover partial overlap, separate classes, denied evidence and a same-count membership swap invalidating the placement pin. The cluster and published binding were not changed.

- **Strategy selection:** [Administrator-defined only](../hardware-inventory-contract.md#administrator-defined-strategy-selection). Resolve exactly one applicable approved mapping per class, project and role. On Janus keep shared RoCE plus Multus even when the source uses composite pairs. Report missing or conflicting mappings rather than switching strategies.

- **Infrastructure context:** [Janus alpha 3](janus-helm.md#alpha-3-infrastructure-metadata) published `infrastructure.provider: ibmcloud`, the H200 instance type and guest virtualization metadata. The restricted consumer verified the new catalog before and after refresh. All 19 recipe outcomes, the selector and RDMA mapping stayed unchanged.

- **Distribution:** [Janus Helm revision 4](janus-helm.md#alpha-4-resolver-upgrade) uses [adapter `c2af867`](../publishing.md#janus-alpha-4--20-december-2026). The operator retained shared RoCE. The CPU-only refresh preserved the decision and catalog; the [collector](../publishing.md#passive-collector) remains pinned to `d25cead`.

- **Live on Janus:** The [restricted launcher](../../deploy/collector/role.yaml) collected fresh snapshots on both H200 guests without exec. Temporary launcher resources were removed. The administrator approved `h200-8-roce` in shared inventory. The restricted consumer saw the same catalog revision after the manual CPU refresh. CronJob suspended.
- **Offline:** [GPU–NIC locality replay](r5-janus-live.md#offline-locality-replay) found 32 same-NUMA pairs but only eight shared-root pairs per VM. Physical ACS remains unknown.
- **Active GPU validation:** [Four Janus transfers](r5-janus-live.md#gpu-buffer-validation) passed on one local GPU–NIC pair per node. [Registration-specific import](../discovery.md#gpu-buffer-validation) counted two directions each for DMA-BUF and peer memory. The stack pins matched before and after testing. Neither method has pool-wide coverage.
- **Allocation decision:** Keep the [first round](../distributed-inference-inventory.md#first-release-scope) to the existing standard GPU paths and `composite.dra.io/gpu-nic-pair`. For [partial-node RDMA prefill/decode](../hardware-inventory-contract.md#partial-node-prefill-and-decode), qualify per-port SR-IOV or the existing composite resource. Phase 0 used whole-node shared RDMA. Independent GPU and NIC DRA configuration remains deferred.
- **Class discovery:** [Janus readback](r5-janus-live.md#recipe-independent-class-discovery) produced one candidate with two members. Each had eight physical GPUs, eight shared units and eight composite endpoint matches. These are alternative offers. A synthetic SR-IOV fixture verified the eight-PF × eight-VF capacity calculation; no live VF allocation was tested.
- **Local hardware review:** [Local decisions](../classes.md#local-hardware-approval) are distinct from shared publication. Use `adapter shared catalog` and `adapter shared match` for Janus.
- **Future administrator UI:** The [local class API](../classes.md#class-review-api) and CLI use `review_classes`. `approve_class` and `revoke_class` are library operations exposed through the CLI. HTTP remains read-only.
- **Catalog screening:** [Shared Janus matching](janus-helm.md#alpha-2-publication) returned identical reviewer and operator reports after the reviewer-only DataScienceCluster list grant: three exact-version suggestions, one older suggestion, three indeterminate and twelve unsupported.
- **First-stage scope:** [All seven P0 deliverables](../first-stage.md#p0--required-work) are agreed. The first release uses [versioned ConfigMaps](../shared-inventory.md) with distinct editor, publisher and consumer access.
- **Offline verification:** `shared refresh` never reads or writes `iha-staged`. Tests preserved drafts across refresh, rejected stale reviews, withheld changed bindings, retained unaffected classes and exercised write conflicts. Per-role overrides and live composite publication remain open.
- **Whole-node decision:** Dedicated whole-node GPU requests exclude similar GPU replicas. Other NIC users are the site’s responsibility. [Read-only comparison](janus-helm.md#whole-node-policy-review) of the same draft returned zero blockers and one advisory with the updated reviewer. No change to RDMA units or the cluster.
- **Project binding resolver:** [Read-only Janus review](janus-helm.md#project-specific-binding-review) using the working tree and alpha 3 publication resolved all three distributed entries for `kimi-k3`. Source metadata is still missing. Explicit eight-port Kimi-K3 replay matched the Phase 0 target apart from the approved selector additions. No live deployment or approval change.
- **Composite target:** [Janus read-only inspection and in-memory replay](janus-helm.md#composite-target-replay) verified the renderer released in alpha 4. An approved `compositeRoce` mapping emits the pair resource alone; no adapter-authored component requests, claims or Multus annotations. Live Janus still uses shared RoCE.
- **Live composite checks:** [One, two and eight pairs passed](janus-composite.md#multi-pair-results) in separate pods on one Janus VM. All endpoints and shadow allocations matched. The two-pair cleanup showed that host interfaces and complete offers can return after claims disappear. Confirm both before reusing the worker. All probe resources were removed; the approved shared mapping remains active.
- **Composite qualification paused:** [Concurrent claims](janus-composite.md#concurrent-allocation) matched eight distinct pairs. Host interface names changed after cleanup. In-pod isolation, independent reuse and multi-node preparation remain open. Keep the administrator-selected strategy; no automatic switching.
- **P1-11:** [Recipes belongs inside the ConfigIQ plugin](../first-stage.md#11-recipes-in-configiq) as a left-nav item. Use Yuchen’s v1.4 combined mockup for recipe details and sizing transitions. Keep the future administrator UI separate.
- **P1-12:** After the [synthetic lifecycle test](janus-helm.md), the [clean Janus installation](janus-helm.md#clean-administrator-install) remains deployed. All 28 authorization checks passed. The GHCR refresh Job preserved the draft. Second-operator rehearsal remains open; the L4 lab is excluded.
- **P1-13:** The fork-only checkpoint and GHCR image were explicitly approved and published. [Upstream proposals](rhaii-upstream-plan.md) remain local. **Each further push or PR needs separate explicit approval.**

## Deferred items

- **SLO-based recipe matching:** The catalog has too few comparable recipes to filter or rank by service-level objectives. For now, suggest recipes for the selected model by approved hardware capability and placement. ConfigIQ can still collect SLOs for custom sizing. Revisit matching when multiple recipes have comparable performance evidence for the same model and workload.

- **Placement extensions:** preferred affinity, `matchFields`, pod affinity, automatic discovery of project admission defaults and prefill/decode role resolution. Equality and required label affinity apply to aggregate and PP2 leader/worker layouts.

- **Does the route metric matter?** [Janus teardown](janus-composite.md#cleanup-and-limits) changed one connected IPv4 route metric from 121 to 126. Later, check whether this changes path selection or traffic behavior, including when competing routes exist. Not a prerequisite for multi-pair qualification.

- **Auto mode:** Defer strategy ranking, source-allocator preference and automatic fallback. Discovery continues to report all offers. Changing the selected strategy requires administrator review and approval.

- **Assisted hardware remapping:** [Three-way comparison plan](../shared-inventory.md#tracked-follow-up-hardware-replacement). Preserve applied and staged intent when an identity changes; require manual remapping and a fresh approval for now.

- **Cross-version RHOAI manifest adaptation:** Keep [older same-major recipes visible with a warning](../classes.md#catalog-wide-matching). Defer adapting an older manifest for a newer release until the source and target versions are qualified together. The first case is RHOAI 3.5 → 3.6. [Janus screening](r5-janus-live.md#catalog-screening) verified suggestions only.
- **Bare-metal comparison:** Wait for the owner to confirm access before the [bare-metal replay](../distributed-inference-inventory.md#bare-metal-replay-plan). Offline work can proceed independently.

**Phase 0 live inference passed.** The [adapted Kimi-K3 manifest](../../fixtures/kimi-k3/rhoai-3.6/README.md) reached Ready in 24m 43s and returned HTTP 200 with the expected answer. See the [live run record](phase-0-janus.md) for NCCL transport, startup timing and TLS limitations.

## Janus handoff

| Item | Evidence and limits |
|---|---|
| Platform | RHOAI 3.6 target, two eight-H200 VMs. The pipeline preset is installed. The exact Kimi-K3 checkpoint reported 2/2 downloaded copies. Recheck launch behavior and access under the serving UID. |
| Node prerequisites | [SBR v1.10.0 installer](https://github.com/thameem-abbas/toolbox/tree/main/openshift/networking/sbr) added `sbr-v110` alongside managed `sbr` on both nodes. The installer was temporary; replacement nodes need verification and installation. |
| Network test | [R1 evidence](r1-multus.md): eight temporary Multus host-device attachments per pod, DHCP, SBR tables 100–107, MTU 9000 and RoCEv2 GID 3. Both directions passed 8 same-subnet and 56 cross-subnet pairs each. |
| Port speed | [Single-port host-memory test](r5-janus-live.md#follow-up-single-port-bandwidth-measured): 386.11 Gb/s mean one-way on `mlx5_0`, despite guest reports of 200 Gb/s. [Driver investigation](janus-vf-speed-discrepancy.md) and [rate handling](../discovery.md#link-rates-and-measured-throughput). |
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
| R5 · [Passive inventory](r5-passive-inventory.md) | [Packaged collection](r5-janus-live.md#packaged-collector), [locality replay](r5-janus-live.md#offline-locality-replay) and [snapshot import](../discovery.md#optional-passive-rhaii-snapshots) passed | [Running stack matched](r5-janus-live.md#passive-gpudirect-stack-check); [GPU-buffer results](r5-janus-live.md#gpu-buffer-validation) apply only to tested paths. Physical comparison deferred. |
| R6 · [Resource providers](r6-resource-providers.md) | Design investigation complete | Review allocation versus attachment evidence and provider fixtures. |
| R7 · [Hardware classification](r7-hardware-classification.md) | [Candidate generation and catalog matching](../classes.md#catalog-wide-matching) exercised on Janus | Complete reference NIC specifications and shared persistence. |
| R8 · [API specification](r8-api-contracts.md) | First version `hardware.inference.openshift.io/v1alpha1` pending group ownership confirmation | Nominal GPU memory, [split-domain matching](../hardware-inventory-contract.md#recipe-fit-and-nvlink-domains) and decision precedence agreed. [Single-node TP8 fixture](../../fixtures/glm-5.3-flash/rhoai-3.6/README.md) added. |
| R9 · [Playbooks hardware profiles](r9-hierarchical-playbooks-profiles.md) | Flat profiles, mandatory form factor and interconnect, whole dedicated GPUs only | Require participating port count and per-port speed for multi-node recipes. Defer automated MTU and GID checks. |

## Before repeating Phase 0 inference

1. Confirm the [Phase 0](../phase-0-multi-node-manifests.md) site binding, project, maintenance window, idle GPUs and exclusive ports. Check both nodes still match the tested PCI, DHCP and SBR configuration.
2. Review the pinned manifest diff for **both** roles: one replica, PP2 × TP8, no composite keys, one writer for each resource, identical approved placement and all eight attachments. Verify how the pinned runtime parses the worker's `--port 8000` from both the PP preset and `VLLM_ADDITIONAL_ARGS` before accepting the launch.
3. Separately authorize the live run. Verify admission, placement on distinct nodes, effective resource and network assignments, actual transport, readiness and inference. Record teardown and any host drift. Host-buffer connectivity does not prove GPUDirect or performance.
