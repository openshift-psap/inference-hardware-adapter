# R7 · Hardware classification and recipe compatibility

17 December 2026 · Design review, based on published sources and recorded observations. **Publish a pool only when every selected node can stand in for every other node under the approved profile. Match a workload separately.** A two-node pool can be eligible, match one pipeline, fail a larger pipeline and have no GPUs free at the moment.

This applies the [inventory contract](../hardware-inventory-contract.md) to the [Phase 2 publisher](../distributed-inference-inventory.md#delivery-phases) and the same static inputs in Phase 0. The fixtures below are offline review cases. No new collection, qualification or API changes; R8 remains deferred.

## Compose capabilities, reachability and allocation

Resolve each reference by name and approved content revision in the target cluster. The following are logical comparisons, not fields to add to the draft schema. See [document boundaries](../hardware-inventory-contract.md#document-boundaries).

| Component | What must hold for every member | What stays separate |
|---|---|---|
| `HardwareProfile` | Exact accelerator vendor, model, variant/form factor, nominal memory class, physical count per node, partition shape and sharing mode. Match required GPU peer connectivity and host architecture. Meet explicit per-device capacity, CPU and host memory minima. | A physical GPU, a MIG instance and a time share are different units. More memory or a newer GPU does not substitute for another SKU. |
| `NetworkProfile` | Exact adapter variant, transport, participating port count and arrangement, RDMA capability and required features, including GPUDirect or locality when specified. Compare each participating link's speed separately. | Resource keys, NAD names and rail aliases are site details. `none` explicitly requires no RDMA; unknown networking is not `none`. |
| `FabricGroup` | One transport, resolved Node UIDs, specific participating endpoints and all-to-all evidence for that set. | Identical NICs on isolated fabrics do not form one pool. A group name is not a capability. |
| `DeploymentProfile` | One hardware and one network revision, the required group for distributed RDMA, and approved allocation and attachment rules for each role. Resolve `spec.nodeType` to exactly one catalog entry. | Use the catalog selector directly. Allocation methods may differ from the source only under an explicit, supported mapping that preserves the required capabilities. |

For example, reuse `h200-8` with `roce-8x200g` on group A or B as **two** classes, with `ib-8x400g` on C as a third, or with `none` and no group reference for independent replicas. These are illustrative names, never parsed requirements. The IB class cannot satisfy a RoCE recipe. A node used without RDMA need not lose its existing fabric assignment.

## Decide membership before matching

1. **Resolve identity.** Use [R5's private snapshot](r5-passive-inventory.md#proposed-private-snapshot). Join by cluster, current Node UID, observation scope and PCI function, checking GPU UUID or HCA and port identity. Keep PFs, VFs, partitions, shares and claims distinct. Reject stale name reuse and incomplete slice generations. Optional composite pairs reference existing devices; removing them cannot change physical counts.
2. **Compare every member to the same requirements.** Check each device and required path, not the first row, sum or average. Full NVLink/NVSwitch needs affirmative evidence for every participating GPU pair. Missing cells are unknown; a confirmed absent required path fails. CPU and host memory can differ above the guaranteed floor. Interface names, PCI numbering and NUMA IDs can differ if the binding works everywhere. A required affinity must be proven, not inferred from matching PCI roots. Split unlike candidates before approval.
3. **Check the entire fabric.** Resolve all group selectors first. A UID belongs to zero or one group; overlap withholds affected fabric classes, never first-match wins. For each ordered pair of distinct nodes, require every participating source port to reach every participating destination port. With *n* nodes and *p* ports each, that is *n(n−1)p²* paths, excluding management interfaces. Accept an explicit all-to-all declaration initially or complete matching validation. Partial success alone is unknown; one known failure invalidates the group even with a declaration. Never silently shrink the group to a passing subset. [Fabric invariant](../hardware-inventory-contract.md#3-mandatory-fabric-invariant)
4. **Prove selector closure.** The nonempty selector's actual UID set must equal the approved set. AND `node-type`, `fabric-group` and `eligible=true` for managed distributed classes. Omit fabric constraints for `none`; check the resulting set again. A trusted static instance-type selector works only while it selects exactly the intended pool. If a selector admits a nonmember, withhold it even if enough good nodes exist. Never rely on the scheduler choosing the right subset. [Label matrix](../hardware-inventory-contract.md#4-administrator-label-matrix)

Eligibility is relative to the class guarantees. A missing project NAD can block using a class in that project without disproving its hardware. A known failure of a guarantee shared by the whole class invalidates publication. Catalog consumers get only opaque names and selectors; raw evidence and approval records stay private. Empty catalog, failed lookup and access denial are distinct.

## Evidence and conflicts

Use [authority by fact](../hardware-inventory-contract.md#source-authority-and-visible-conflicts), not a global source ranking. RHAII describes local devices and topology; Node status describes allocatable quantities; GPU Operator policy describes sharing. Operator policies and complete current resource pools describe exposure; project NADs describe attachment. Administrators define groups and approve equivalence. Only matching measurements establish tested behavior.

Keep source revision, time, units, scope, coverage, both conflicting values and their effect. Compare like facts: guest visibility does not contradict hidden host wiring; eight advertised shares and eight ports answer different questions. Do not vote, take the newest assertion blindly or turn missing into false. A stale observation remains history. Discovery never starts a probe to resolve doubt.

| Evidence | Effect |
|---|---|
| Two current sources disagree on the same required GPU identity | Withhold that membership; report `conflicting_evidence`. A generic H200 label alone leaves SXM unproven, not contradicted. |
| Disputed GPU–NIC locality, no locality requirement | Show the conflict; allow an otherwise valid `none` class. Block a mapping that depends on that pairing. |
| Administrator declares connectivity; one matching directed path failed | Suppress dependent classes immediately. Report `fabric_connectivity` and the contradiction, not merely an unknown. |
| GPUDirect required | Apply the [support matrix](../hardware-inventory-contract.md#2-gpudirect-rdma-support-matrix) per required path. DMA-BUF needs confirmed MOFED; inbox-only fails, unknown provenance blocks. Peer memory separately needs compatible OFED and loaded `nvidia_peermem`. Unknown registration cannot qualify. |

For GPUDirect, retain `expected` passive support, `declared` support on a supported but incompletely observed stack and `validated` matching GPU-buffer success separately. Explicit disablement, unsupported stacks and known active failures block. A positive declaration cannot override negative evidence. Host-buffer success does not validate GPU transfers. See [R5 stack checks](r5-passive-inventory.md#passive-gpudirect-rdma-assessment).

Show sanitized conflicts alongside the affected class and role even when nonblocking. For example: “Worker: sources disagree on GPU–port affinity. This binding requires fixed pairs; deployment blocked.” Include the affected field, expected and observed facts when safe, severity and whether the result depends on them. Keep identifiers out of public explanations.

## Approval and change handling

The administrator reviews the candidate's supporting evidence, unresolved conflicts, exact selector and UID set, profile revisions, participating ports, connectivity basis and role mappings. Include resource units, coverage guarantees, claims, project attachments, container, allocation writer and exclusivity assumptions. Record who approved which content revision, when and on what evidence. A successful test does not grant approval.

Under the [publication rules](../hardware-inventory-contract.md#approval-and-publication), hash normalized decision inputs, including declarations, effective capabilities and binding contents. Ignore incidental ordering and refresh times. A timestamp-only rerun keeps approval. A replacement UID, changed port set, changed sharing policy or edited NAD mapping requires review even under the same name. Rerun after changes; no TTL or watcher.

Suppress affected entries before changing membership or on known failure. Reconcile the approved report and labels, remove obsolete membership, then verify selector resolution and revision before publishing. Withhold affected entries on partial failure; do not restore a stale revision. Recheck the pinned inputs at review and submission; reject stale confirmation. Unaffected classes remain available.

## Match one selected configuration

Use the pinned Playbooks platform artifact **or** a supported evaluated ConfigIQ configuration. Preserve that source's runtime, precision, flags, parallelism and role differences. [No cross-source argument reconciliation](../distributed-inference-inventory.md#serving-configuration-ownership). Resolve trusted requirement mappings; neither a slug nor an omitted requirement supplies evidence of equality.

- **Exact shape.** Check GPU and network requirements above, platform/runtime support, role counts, replicas and placement together. For a whole-node layout, two 8-GPU nodes cannot be replaced by one 16-GPU node or four 4-GPU nodes. A larger requested target is `target_exceeds_recipe`: direct it to ConfigIQ, never expand the recipe or strand GPUs inside a whole-node allocation.
- **Speed exception.** Lower comparable per-link speed alone yields `network_speed_below_reference`, still `compatible`; explain possible performance impact and optionally offer sizing. Equal or faster links need no warning. Never offset a missing port with bandwidth or waive a different adapter, transport or RDMA feature. Compare like units and scopes, not aggregate bandwidth against a per-port rate.
- **Joint fit.** Check distinct nodes, per-pod allocatable CPU/memory, accelerators, concurrent port/pool demand, placement constraints and rollout overlap. Every node the role can land on must support its binding. Do not add overlapping provider pools. A fit is structural, not a reservation, scheduling prediction or readiness result.
- **Binding.** For every RoCE role, including composite, require a project-resolvable Multus NAD selection per participating interface. Check effective quantities and a single writer per resource per container. A claim must not duplicate an extended resource. A shared unit does not guarantee exclusive NIC access. Eight pooled VFs do not guarantee eight-port coverage. See [R1 allocation rules](r1-adaptation-matrix.md#network-allocation-per-serving-container).

Return all applicable [reasons per candidate and evaluated revision](../hardware-inventory-contract.md#compatibility-results). Known differences are `mismatch`; missing or disputed necessary facts, unavailable providers or missing bindings are `indeterminate`; unrepresentable layouts or mechanisms are `unsupported`. No blocker permits a deployable manifest. Permission denial is separate. Missing site evidence is not a sizing problem. For surplus, customization or no suitable recipe, hand off **model and user intent only**; ConfigIQ asks for SLOs. A handoff does not promise renderer support.

## Replay fixtures

### Kimi-K3: distinguish source, observation and assumption

**Reference.** [Playbooks profile revision 3][profile] requires eight NVIDIA H200 SXM GPUs per node, NVLink, x86_64, at least 512 GiB host memory and RoCE RDMA. It does **not** establish NIC topology, adapter model or bandwidth. The [RHOAI 3.6 artifact][manifest] uses MXFP4, one TP8 × PP2 group, leader and worker on distinct nodes, each with 32 CPUs, 512 GiB and eight composite pairs. Keep GID index 3 and DMA-BUF disabled; neither proves peer memory. See [R1's pinned digest and role matrix](r1-adaptation-matrix.md).

**Recorded Janus evidence.** The [API snapshot](../distributed-inference-inventory.md#janus-observed-api-snapshot) shows two guests, eight unshared H200s each, eight 200 Gb/s interfaces and eight shared slots each. [R3](r3-janus.md) separates nominal cloud rates from observed rates. [R1](r1-multus.md#eight-ports--live-result) passed 128/128 directed RoCEv2 host-buffer paths with temporary NADs and no GPUs. The [subsequent live run](phase-0-janus.md) served inference using persistent NADs. This demonstrates a specific manual substitution, not automatic equivalence: the snapshot does not establish SXM identity, the complete GPU peer matrix or a reference NIC variant. There is no recipe speed baseline for a 400→200 warning.

**Memory boundary.** [NVIDIA lists 141 GB for both SXM and NVL](https://www.nvidia.com/en-us/data-center/h200/#specifications). The [profile][profile] says `memory_per_gpu_gib: 141`; the [source schema][schema] requires a positive number when present but does not say nominal versus minimum. Janus GPU slices report `143771 Mi` per device = 140.401 GiB rounded for display. These are not free-memory measurements.

| Interpretation under test | Expected result |
|---|---|
| Explicit minimum 141 GiB in comparable device capacity units | 144,384 MiB required; 143,771 MiB is 613 MiB short **per GPU**. `mismatch`, even if the other seven exceed the minimum. |
| Confirmed nominal SKU descriptor, no separate capacity floor | Compare the independently established exact variant and nominal class. Retain the observed value; the numeric difference alone does not fail the SKU check. |
| Meaning or comparability unresolved | `indeterminate` for that check. Do not round up, invent a tolerance, relabel GB as GiB or infer SXM from memory. |

**Synthetic passing case K.** Assume the nominal interpretation is confirmed, both exact SXM sets and full peer matrices are proven, and a reviewed reference supplement establishes adapter X, eight RoCEv2 ports and the required features. Assume matching targets, complete group evidence, approved mapping, exclusive port access and all remaining execution checks pass. Apply the same exact selector to both roles. Replace composite requests and limits in each `main` with eight dedicated `nvidia.com/gpu` and **one** shared `nvidia.com/roce`, plus [NADs 1–8 mapped to rail0–rail7](r1-multus.md#persistent-janus-attachments--17-december-2026). Result: `compatible` for review, 16 GPUs, two shares, 16 attachments, 64 CPUs and 1,024 GiB requested. No guaranteed pair alignment or performance equivalence. [Live exit criteria](../phase-0-multi-node-manifests.md#phase-0-exit-criteria) remain separate.

### Change one condition at a time

| Fixture | Expected result |
|---|---|
| K, synthetic reference 400 Gb/s per port; target 200 | Compatible with speed warning. Change adapter X to Y too: `mismatch`, `network_adapter`, retain warning. |
| K, one member uses MIG or H200 NVL | Reject mixed membership. A separate homogeneous NVL class still mismatches SXM. |
| K, two valid nodes in isolated groups | Cannot combine; `insufficient_nodes` per group. Overlapping group selectors instead block both affected assignments. |
| K, one of 128 paths fails; alternatively only 127 tested without declaration | Failure invalidates group; incomplete coverage alone is `indeterminate`. |
| K, worker lacks one NAD or aggregate eight-VF allocation lacks port guarantees | `indeterminate`, `missing_binding` for worker; no partial artifact. |
| K, target two 16-GPU nodes | `mismatch`, `gpus_per_node` and `target_exceeds_recipe`; size with ConfigIQ. |
| K, only one eligible node; alternatively two eligible nodes currently busy | First: `insufficient_nodes`. Second: structural match unchanged; no assurance of immediate deployment. |
| Single-node aggregate with `none`, adequate local resources, unknown RDMA | Eligible without fabric or NAD. Independent replicas do not create an RDMA requirement. |
| Same observations reordered; then replace a node under the same hostname | First retains revision. Second withholds affected selection pending reassessment and approval. |

## Open decisions and recommendations

| Decision needed | Recommendation and basis |
|---|---|
| Meaning of Playbooks GPU memory | Ask Playbooks maintainers to distinguish nominal SKU metadata from a hard per-device floor for the [pinned profile][profile]. Until confirmed, use the unresolved case above; never silently weaken a minimum. |
| Incomplete reference NIC identity or layout | Require a versioned, source-backed supplement reviewed by the recipe owner and site administrator. Site approval alone cannot reconstruct missing reference facts. Keep the [Phase 0 substitution](../phase-0-multi-node-manifests.md#adapter-decision-table) explicit and scoped. |
| Mixed or unknown speeds | Keep speed advisory. Report the slowest comparable participating link and affected count; disclose missing or disputed rates without claiming parity. Do not let a missing speed mask unknown link state or transport. [User journey](../distributed-inference-inventory.md#user-journey) |
| Spare matching nodes outside the requested target | Count only the requested layout for surplus. A two-node request in a four-node interchangeable pool still uses two; explicitly targeting all four goes to sizing. The [contract](../hardware-inventory-contract.md#compatibility-results) leaves this distinction open. |
| Several blockers or conflicts at once | Recommend `unsupported` before known `mismatch` before `indeterminate` for the summary, retaining every reason. Show a visible class summary and role-level detail at review. [Conflict visibility](../hardware-inventory-contract.md#source-authority-and-visible-conflicts) |

[profile]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/hardware-profiles/nvidia-h200-sxm-8x-nvlink-roce-r1.yaml
[schema]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/schema/hardware-profile.schema.json
[manifest]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml
