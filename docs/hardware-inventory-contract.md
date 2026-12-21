# Hardware inventory contract · proposed v1alpha1

This design defines the proposed contracts for the [shared adapter](distributed-inference-inventory.md). The existing [JSON Schema](hardware-inventory-v1alpha1.schema.json) covers the initial `NodeTypeCatalog` and `HardwareInventory` examples only. The design below extends that draft. These are logical documents, not installed Kubernetes CRDs.

**API decision:** `hardware.inference.openshift.io/v1alpha1`, subject to group ownership confirmation. Examples using `inventory.rhaii.io/v1alpha1` below illustrate the original internal draft only. The [R8 proposal](research/r8-api-contracts.md) describes the first release contract. Label prefixes are independent of API group names.

## Document boundaries

**First-release storage:** [three namespaced ConfigMaps](shared-inventory.md)
hold private `HardwareInventory`, administrator-edited `HardwareBinding`
and consumer `NodeTypeCatalog` documents. `HardwareBinding` is the initial
editable subset of the deployment profile design below. The draft schema
for the original examples does not validate the new storage envelopes.

**Playbooks authoring decision:** keep standalone, flat hardware profiles. No inheritance, parent resolution or override precedence in the matcher. Preserve existing profile IDs, revisions and provenance. The adapter's internal records below are not a checklist of required Playbooks fields. Keep workload-specific CPU and memory requests in the recipe and site allocation details in the deployment binding.

## Minimum flat profile for Quick Deploy

The [Playbooks proposal](research/r9-hierarchical-playbooks-profiles.md) adds two required accelerator facts: `form_factor` and `intra_node_interconnect`. Only whole, dedicated GPUs are supported. Detect MIG, time-slicing and MPS to explain rejection, not to offer them. Do not infer active partitioning from MIG capability alone. Shared RDMA is independent of GPU sharing.

If the selected recipe requires multiple nodes, its referenced profile must specify the transport, RDMA requirement, participating ports per node and reference speed per port. Check the obligation at the recipe/profile join. A single-node recipe may omit networking. Extra management or unused ports do not contribute. Link speed must be documented, but a slower comparable target link is advisory. Missing reference data and lower observed performance are different cases.

Use the selected recipe's effective per-role CPU and memory requests after platform overrides, checking each pod against its node and joint placement. Do not require a second copy on the hardware profile. Record MTU and GID evidence when available; automated selection and performance qualification are deferred.

### Recipe fit and NVLink domains

Evaluate the selected recipe's footprint, not the cluster total. If two eight-GPU nodes are needed and four suitable nodes exist, use two. Ignore unused NICs and unselected ports. Do not resize, redirect or warn solely because capacity is spare. If the target has only two four-GPU nodes, it cannot run a single TP8 stage per node. Offer ConfigIQ for a different layout. Also offer sizing when the recipe misses the user's SLO or lacks performance evidence for the requested workload. Pass intent only.

Eight H200s in two isolated four-GPU NVLink domains are not one eight-GPU domain. For a TP8 recipe:

- Unknown domain evidence → `indeterminate`. Obtain the peer matrix; do not infer a full domain from a count or `nvlink` label.
- Known 4+4 split without a matching Playbooks performance record → `unsupported` (`untested_nvlink_domains`). Show a prominent warning and withhold Quick Deploy. A generic eight-GPU result is insufficient.
- A record for that recipe revision, workload, TP8 layout and split topology permits review against the recorded layout. Verify the other requirements and SLOs; never represent the split as fully connected.
- For ConfigIQ sizing, model the split as **two independent TP4 replicas**, one per domain. Verify that each can hold the model and the runtime can place each replica within one domain. This is a new evaluation, not an automatic rewrite, TP8, or a claim that the current renderer supports that placement.

See the [single-node GLM-5.3-Flash fixture](../fixtures/glm-5.3-flash/rhoai-3.6/README.md).

### Exact participating port count

For each participating node, the approved binding must expose **exactly** the recipe's number of distinct participating data ports. Exclude unused and management ports. Count neither VF allocations nor shared RDMA units as physical ports. Unknown coverage is `indeterminate`; a known count difference is `incompatible` (`port_layout`) and blocks Quick Deploy.

**Deferred substitution:** 8 × 200 Gbps and 4 × 400 Gbps both total 1,600 Gbps on paper. They are not interchangeable. Do not offset a missing port with higher link speed. With the same eight ports, a lower comparable speed alone remains a warning.

### Link rate provenance

Keep the recipe's `referenceMbps`, the provider's `advertisedMbps`, the
device's `observedMbps` and a directional test's `measuredMbps` distinct.
The last is payload throughput on a particular path, not a port capability.
Report conflicting readings without overwriting observations or inferring
another endpoint's performance. See [discovery inputs and example](discovery.md#link-rates-and-measured-throughput).

Use `apiVersion` and `kind` for every document. Profile references resolve by name and approved content revision within the target cluster. Phase 0 may resolve them from static inputs; it does not require a service for each document.

| Document | Responsibility and minimum content |
|---|---|
| `HardwareInventory` | Private observations keyed by Node UID, observation time, scoped device facts, source evidence and conflicts. |
| `HardwareProfile` | Reusable hardware requirements: accelerator variant, count, memory, partition/sharing mode, peer connectivity, CPU and memory. This is an adapter concept, not a dependency on the RHOAI resource of the same name. |
| `NetworkProfile` | Reusable network capabilities: adapter, transport, port count, link speed and required RDMA features. An explicit `none` profile means no RDMA requirement, not unknown networking. |
| `FabricGroup` | Administrative reachability domain: selector, resolved node UIDs, participating ports, transport and connectivity evidence. |
| `DeploymentProfile` | Compose hardware and network profile references, a fabric group for distributed RDMA, and approved resource bindings per role. `spec.nodeType` identifies the catalog entry. |
| `NodeTypeCatalog` | Sanitized class names and nonempty selectors visible to consumers. Optional reviewed infrastructure context. Keep publication revision in catalog metadata. |
| `CompatibilityResult` | Class, evaluated revision, decision, reasons, warnings and visible conflicts. |
| `ManifestAdaptationRequest` | Pinned platform artifact or supported evaluated configuration, target class, expected profile revision and allowed site inputs. Separate from the intent-only sizing handoff. |
| `ManifestAdaptationResult` | Compatibility result and input revisions; on success also the exact adapted manifest, digest and field-level diff. No deployable object on a blocking result. |
| `ValidationReport` | Reserved for later active measurements. No Phase 0 dependency. |

One `h200-8` hardware profile can pair with `roce-8x200g`, `ib-8x400g` or `none` to form distinct deployment classes. A `none` profile needs no fabric group. Two pools with identical equipment but separate fabrics remain distinct. A profile describes capabilities; a group describes which endpoints can communicate.

## 1. Shared Playbooks and ConfigIQ projection

```json
{
  "apiVersion": "inventory.rhaii.io/v1alpha1",
  "kind": "NodeTypeCatalog",
  "nodeTypes": [{
    "name": "h200-8-roce-a",
    "nodeSelector": {
      "inventory.rhaii.io/node-type": "h200-8",
      "inventory.rhaii.io/fabric-group": "roce-a",
      "inventory.rhaii.io/eligible": "true"
    }
  }]
}
```

Names are opaque, unique catalog keys. Never parse GPU counts, transport or NIC requests out of a name. One entry selects one homogeneous pool. All selector terms are ANDed and copied to every participating pod. For Phase 0 a trusted existing selector such as `node.kubernetes.io/instance-type` is sufficient only when it identifies exactly that pool. No new labels are required for static fixtures. An empty catalog means no eligible types; lookup failure is a separate error. Never render an empty selector.

### Placement boundary

**Recommendation input:** use the last administrator-approved hardware
snapshot, including the full dedicated GPU shape, topology, node counts
and approved allocation mappings. Do not subtract running pods or claims,
or infer a smaller class from devices temporarily in use. Discovery and
refresh are administrator operations, not prerequisites for each suggestion.
For example, two approved eight-GPU nodes still fit TP8 × PP2 when both
are busy. A placement constraint allowing only one of them does not fit.
If the snapshot lacks evidence for a constraint, report indeterminate.
Deployment review can check for drift separately; Kubernetes handles
resource availability at scheduling time. Use a trusted
[capability export](shared-inventory.md#export-capabilities-for-offline-matching)
for disconnected searches; it grants no deployment authority.

**P0 invariant:** the administrator selector defines the maximum eligible
pool. Recipe and caller selectors may narrow it, never expand it. Keep
the published selector intact; AND the role's original `nodeSelector`,
common caller terms and role-specific terms into the rendered copy.
Conflicting values for one key are incompatible, never last-writer-wins.

Preserve the approved equality map in `nodeSelector`. Evaluate and render
`affinity.nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution`
alongside it. Expressions within a term are ANDed; terms are ORed. To AND
recipe, common and role-specific requirements, take one term from each
source per combination and concatenate their expressions. Never append
independent constraints as alternatives. Count each matching node once.
An empty term matches nothing. Reject empty term lists and unsupported
fields; withhold layouts exceeding 256 combinations per role.

`In` and `NotIn` require nonempty string lists. `NotIn` also matches a
missing key. `Exists` and `DoesNotExist` test key presence, including
empty label values, and take no operands. `Gt` and `Lt` require one
integer string; missing or nonnumeric node values do not match. Required
affinity needs live membership evidence and participates in the placement
pin even when different expressions currently select the same nodes.

Let P be the approved member set and U the nodes satisfying the combined
non-administrator terms. Evaluate each approved class separately:

| Relationship | Result before resource checks |
|---|---|
| No additional terms, equal membership, or U contains P | Retain P and every compatible term. |
| U is a strict nonempty subset of P | Use U. |
| Both sets have members outside the intersection | Restrict to the intersection and warn `selector_partial_overlap`. |
| Disjoint | `incompatible` with `selector_no_overlap` or `selector_conflict`. |
| Cannot verify the additional constraints | `indeterminate` with `selector_unresolved`; withhold the manifest. |

For each supported role use the CPU and memory floor of its eligible nodes.
PP2 requires nonempty leader and worker sets and at least two distinct nodes
in their union. One matching node per role is insufficient if they are the
same node. No cross-class pooling. These are structural capacity checks,
not a measurement of free resources. Approval, fabric and hardware evidence
are still checked for the entire published class.

Pin effective role selectors, capacity floors and hashes of sorted member
UIDs separately from administrative approval. A membership change can
invalidate a deployment review even if the rendered YAML is unchanged.
See [CLI and API usage](shared-inventory.md#narrow-placement).

### Infrastructure context

`infrastructure.provider` qualifies the instance type for reference lookups.
Use `(provider, instanceType)` together, never a SKU alone. Keep this separate
from allocation providers, hardware identity, recipe compatibility and
placement. The selector remains authoritative; `virtualization` describes
the snapshot scope, not a conclusion inferred from a cloud name. No raw
provider ID, zone, account or instance identifier belongs in the catalog.
See [opt-in publication](shared-inventory.md#optional-infrastructure-metadata).

### Deployment profile · adapter only

The catalog remains minimal. The cluster-side adapter resolves `spec.nodeType` against exactly one catalog entry by name. Use its selector directly, never duplicate it in the profile. Pin the profile revision for review. A class summarizes homogeneous hardware; node count indicates structural fit, not availability. The site must explicitly approve a matching resource and attachment recipe. This example is a **static test fixture** for the [Kimi-K3 handoff](phase-0-multi-node-manifests.md), not a live allocation or measured capability.

```json
{
  "apiVersion": "inventory.rhaii.io/v1alpha1",
  "kind": "DeploymentProfile",
  "metadata": {"name": "synthetic-kimi-composite", "revision": "fixture-1"},
  "spec": {
    "nodeType": "h200-8-roce-a",
    "hardwareProfileRef": {"name": "h200-8", "revision": "fixture-1"},
    "networkProfileRef": {"name": "roce-8x200g", "revision": "fixture-1"},
    "fabricGroupRef": {"name": "roce-a", "revision": "fixture-1"},
    "bindings": [
      {"role": "leader", "mode": "composite", "resources": {"composite.dra.io/gpu-nic-pair": 8}},
      {"role": "worker", "mode": "composite", "resources": {"composite.dra.io/gpu-nic-pair": 8}}
    ]
  }
}
```

`bindings` describes per-pod accelerator and network allocation, not CPU or memory overrides. Use one binding per required role. `resources` maps extended resource names to positive integer units; `claimTemplates` and `attachments` are approved project-local references. `shared`, `sriov`, `dra`, `composite` and `device-plugin` describe allocation semantics, not hardware models. Resolve references, check each role and reject duplicate writers, including admission injection. A DRA claim may own GPU, NIC or both. Never double request a device. Only declared and supported mappings may render; schema validity alone cannot assert equivalence. For `none`, omit `fabricGroupRef`; distributed RDMA requires a matching group and transport. Keep credentials out of these documents.

The composite example describes the source allocation. For the Janus shared RDMA target, both roles must consume the full node's dedicated GPU set. The administrator supplies the RDMA quantity and confirms full required NIC exposure. The platform does not enforce individual GPU–NIC alignment. Never derive the quantity from the pair count. Before release, discovered candidates require administrator approval of the exact revision.

The adapter returns compatible class IDs or a specific mismatch/unknown reason. Match Playbooks requirements or evaluated ConfigIQ systems against trusted catalog mappings, not slug text. The initial sizing handoff passes only model and user intent; ConfigIQ collects SLOs. Keep profile and recipe details out of the handoff.

### Accelerator reference catalog

Use the AISimulate SDK directly as the first optional reference provider, aligned with [ConfigIQ's pin](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/pyproject.toml#L25-L26) (`aisim` 0.15.0, build `5be17f85`). Reuse `SupportedSystems` and `load_system_spec` rather than copying GPU specifications or parsing performance data. Keep only the identity aliases needed to match unambiguous variants. A family label alone does not distinguish H200 SXM from NVL.

Both the SDK and a versioned offline snapshot should produce the same normalized reference facts. Record the provider, system ID, source revision and units in provenance. Do not use a provider's system ID as a deployment class key. If the SDK is unavailable, preserve independent recipe matching where evidence suffices. A future `configiq-py` provider should pass the same fixture comparisons without changing consumer contracts or silently changing decisions.

| Fact | Example | Matching rule |
|---|---|---|
| Nominal product class | H200 SXM 141 GB | Identify the variant; this is not an allocation floor. |
| Simulator reference | [AISim `h200_sxm`](https://github.com/redhat-performance/aisimulate/blob/5be17f85/python/aisim/src/aisim_core/systems/h200_sxm.yaml): 141 GiB | Keep separate from observed capacity. Modeled node width and bandwidth are not cluster observations either. |
| Observed device capacity | Janus: 143,771 MiB | Report as observed, never as a recipe minimum. |


Treat Playbooks `memory_per_gpu_gib` as nominal reference metadata. Preserve units and identify model and form factor directly. No minimum GPU memory field, threshold or tolerance is used. Host memory requests and simulator memory feasibility remain separate checks.

### Administrator-defined strategy selection

**First round · 20 December 2026.** Discovery reports allocation offers.
The administrator chooses the strategy through the staged binding. For each
class, project and serving role, the resolver must find exactly one applicable
approved mapping and validate it against the recipe. A missing, ambiguous,
stale or incompatible mapping withholds the manifest and explains why.
Changing strategy requires a new review and approval.

The source recipe's resource key does not override site policy. On Janus,
`h200-8-roce` uses the approved whole-node shared RDMA mapping and eight
Multus attachments, even when the recipe requests `composite.dra.io/gpu-nic-pair`.
Discovering composite offers does not authorize switching to them. For
[driver-managed composite RoCE](shared-inventory.md#driver-managed-composite-roce),
the pair request is the entire pod-level device contract. The site handles
dispatch to component drivers and prepares the network. The adapter must
not add NADs, component requests or explicit claims for that allocation.

Automatic ranking, preference for the recipe's original allocator and
fallback between strategies are deferred. Consumers can display the
selected strategy but cannot override it.

### Partial-node prefill and decode

**Decision · 18 December 2026.** Evaluate allocation per serving pod and
role, not by total recipe GPU count. When an RDMA prefill or decode pod
uses a subset of a node's GPUs, the first round includes only the following
two allocation designs. Configuring independent GPU and NIC DRA claims
or introducing another pairing mechanism is deferred.

1. **SR-IOV all-port exposure.** Give each pod one VF from each participating
   physical port through verified per-port pools and attachments. Whichever
   GPU subset the device plugin assigns, the runtime can then see the local
   NIC options. Verify actual locality and connectivity separately.
2. **Existing composite resource (`composite.dra.io/gpu-nic-pair`).**
   Use an approved site mapping that already implements the pairing.
   Verify the allocation mechanism, distinct component identities, locality
   and required network attachments. Request the pair once, without also
   requesting its GPU or NIC components. A recipe containing the key does
   not establish that the target cluster supports it.

For eight GPUs and eight participating ports, assuming one GPU per TP rank,
one TP group per pod, homogeneous packing and no rollout overlap:

| Role layout | Pods per full node | VFs per pod | VFs consumed per node |
|---|---:|---:|---:|
| TP1 | 8 | 8 | 64 |
| TP2 | 4 | 8 | 32 |

The 64-VF workaround provisions eight VFs per port to accommodate TP1
density. Mixed placements count concurrent pods per port, not TP ranks.
VF exposure does not guarantee dedicated physical bandwidth. Do not fall
back to the whole-node shared host-device binding. The current renderer
rejects disaggregated layouts; these are requirements for future support.

### Shared RDMA versus SR-IOV

**Whole-node placement policy · 18 December 2026.** For shared RoCE with
host-device attachments, each serving pod must request all dedicated GPUs
on its node through the same standard GPU resource. The scheduler then
cannot place another replica drawing from that GPU pool on the same node.
This is a structural placement guarantee, independent of current GPU use.
It neither reserves NICs nor excludes consumers using independent allocators.

Administrators and users coordinate other NIC users. Missing or false
`exclusivePorts` means no separate NIC guarantee is asserted and produces
`external_nic_coordination` as an advisory. Do not increase RDMA requests
to consume every share. Keep all-to-all reachability, per-port NAD checks,
resource capacity, dedicated whole-node shape and approval mandatory.
Never extend this assumption to partial nodes or shared GPUs.

The administrator-approved binding specifies **units per pod per resource key**, independently for each role. For SR-IOV, propose one VF per participating physical port as the starting policy, subject to administrator approval. Separate what a node advertises, what each pod consumes and which physical ports it must reach. A resource name such as `nvidia.com/roce` does not identify the allocation model. The Janus value `1` is not a default. See the [Kimi-K3 allocation matrix](research/r1-adaptation-matrix.md#network-allocation-per-serving-container).

| Site configuration | Node inventory | Pod requirement | Effective request per pod |
|---|---|---|---|
| Janus shared RDMA | Eight interfaces, eight shared slots | One share exposes the verbs devices; eight host-device NAD selections | One shared unit |
| SR-IOV, dedicated pool per port | Eight ports, eight VFs per port | One VF on each port | Eight keys × 1 VF |
| SR-IOV, one aggregate pool | Same 64 VFs | Eight VFs with no distribution requirement | One key × 8 VFs |
| SR-IOV, full VF set | Same 64 VFs | Explicitly require all eight VFs on each of eight ports | Eight keys × 8 VFs, or one key × 64 if the pool contains exactly the required set |

For example, the following illustrative `resources` map is for **one** GPU-serving container in a role binding. Each network key selects a distinct physical port's VF pool. Substitute actual site keys.

```yaml
resources:
  nvidia.com/gpu: 8
  example.com/roce-p0: 1
  example.com/roce-p1: 1
  example.com/roce-p2: 1
  example.com/roce-p3: 1
  example.com/roce-p4: 1
  example.com/roce-p5: 1
  example.com/roce-p6: 1
  example.com/roce-p7: 1
```

For SR-IOV device-plugin bindings, specify the required port set, VF quantity per port or pool, NAD selection per requested VF, target container and resource writer (manifest or admission). Sum VF selections per key **within that container**. For manifest-owned extended resources emit matching requests and limits. For admission-owned resources verify the admitted counts instead of injecting again. DRA claim allocations must not be counted a second time as extended resources.

Eight VFs from a pooled resource do not guarantee one VF from each of eight ports. When coverage matters, require distinct per-port pools or another verified placement guarantee. Otherwise report `missing_binding`. Never consume the full 64 merely because they exist. Check that the required devices, attachments and per-port capacity fit concurrently on each target node, including other roles and rollout overlap. For example, eight pods taking one VF from each of eight ports consume 64 VFs **in total**, not per pod. Report a capacity mismatch if a known pool cannot meet demand.

### Compatibility results

**RoCE binding requirement:** shared host-device and SR-IOV/Multus strategies require one approved project-local NAD per participating interface. Verify each mapping on every eligible node. Never multiply shared requests by attachment count. The explicitly selected driver-managed composite strategy delegates preparation and requires no adapter-authored attachments. If the selected mapping is incomplete, report `missing_binding` and withhold the manifest. See [Janus pod evidence](research/r1-multus.md).

Return a decision per candidate class with a list of reasons. Each reason identifies the affected role, field, code, severity and plain-language explanation, with expected and observed values when safe to disclose. Return all relevant mismatches. Do not encode suggested actions, button labels or retry instructions in the API. The following vocabulary is a design proposal; it does not change the inventory JSON Schema.

| Decision | Example reason codes | Meaning |
|---|---|---|
| `compatible_with_warnings` | `network_speed_below_reference` (warning only) | All hard requirements match. Lower link speed alone warrants a warning and an optional ConfigIQ prompt in the UI. |
| `incompatible` | `accelerator_variant`, `partition_mode`, `gpu_interconnect`, `gpus_per_node`, `gpu_domain_layout` | Known accelerator, topology or layout difference. |
| `incompatible` | `network_adapter`, `transport`, `rdma_capability`, `fabric_connectivity` | Required network adapter or capability differs. A speed warning cannot override these mismatches. |
| `incompatible` | `runtime_version`, `platform_version`, `precision` | Known execution requirement differs. |
| `incompatible` | `insufficient_nodes`, `insufficient_gpus`, `insufficient_cpu`, `insufficient_memory` | The installed eligible configuration cannot satisfy the requested roles jointly. This is not a measure of transient utilization. |
| `indeterminate` | `missing_binding`, `missing_evidence`, `conflicting_evidence`, `provider_unavailable` | Cannot establish a match. Identify the missing or disputed fact; never prescribe an inventory refresh by default. |
| `unsupported` | `unsupported_layout`, `unsupported_binding` | The adapter cannot represent the target. |

An access denial is separate from an empty catalog. Keep every reason and report the highest-priority decision: `unsupported` → `incompatible` → `indeterminate` → `compatible_with_warnings` → `compatible`. Only the last two permit a manifest.

### Source authority and visible conflicts

| Question | Primary evidence |
|---|---|
| Local device identity, memory, topology, NIC characteristics | RHAII discovery, scoped to guest or physical host |
| Allocatable quantities and GPU sharing | Node status and GPU Operator configuration, respectively |
| Resource pools, advertised devices and attachments | Network/SR-IOV operator policies, complete ResourceSlice pools and NADs, respectively |
| Fabric membership and resource equivalence | Administrator-approved definitions |
| Measured behavior | Matching RHAII active validation records |

Conflicts must be prominent to users, even when nonblocking. Identify what disagrees, which requirement is affected and whether deployment can proceed. Expose sanitized explanations, not private device identifiers. Block only configurations relying on the disputed fact. For example, unresolved NIC affinity need not block a single-node recipe that does not use RDMA. Do not bury conflicts in logs or encode a prescribed user action. Exact UI placement remains open.

## 2. GPUDirect RDMA support matrix

| Registration | Stack evidence | Decision |
|---|---|---|
| `dma-buf` | MOFED confirmed | Eligible for passive assessment or administrator declaration. MOFED alone is not proof of GPUDirect operation. |
| `dma-buf` | No MOFED, including inbox-only | Unsupported regardless of administrator capability override. |
| `dma-buf` | MOFED unknown | Withhold eligibility until the stack is confirmed. |
| `peermem` | Compatible OFED and `nvidia_peermem` | Evaluate independently of DMA-BUF. |
| Unknown registration | Any | Do not advertise a GPUDirect-required class. |

Retain passive observations, administrator declarations and active measurements independently with their reasons and timestamps. The report's `gpudirectRDMA` and `evidence` show the effective result and its basis, not the entire evidence history. Match the installed stack, not just operator intent.

| Condition | Effective result for a GPUDirect requirement |
|---|---|
| Unsupported registration stack or known active failure | Block. A positive declaration cannot waive either. Surface contradictory evidence. |
| Administrator explicitly disables capability | Disabled even if observed or measured as supported. |
| Positive declaration contradicts a negative observation | Visible conflict; withhold the capability until resolved. |
| Matching GPU-buffer test passed on a supported stack | Validated, even if other passive evidence was incomplete. |
| Passive evidence incomplete, administrator declares support on a supported stack | Declared, not measured. |
| Passive checks support it; no declaration or measurement | Expected. |
| Otherwise | Unknown. |

## 3. Mandatory fabric invariant

Each node may belong to **zero or one** fabric group. Reject overlapping assignments by resolved Node UID; never pick the first selector or silently assign both. Withhold affected fabric-dependent matches until corrected. Multi-group membership is deferred.

For each ordered pair of distinct nodes **A → B**, every participating port of A must reach every participating port of B. For two eight-port nodes this is 64 source/destination combinations in each direction. Exclude management interfaces. One failed combination invalidates that grouping. A matching rail index, shared subnet or one passing path does not suffice.

Initially accept an explicit `declared` all-to-all guarantee for a homogeneous IB or RoCE group. An incomplete test cannot upgrade this to `validated`. A missing declaration without complete validation is `unknown`. Topology-aware scheduling cannot relax the rule.

## 4. Administrator label matrix

Proposed prefix `inventory.rhaii.io/` (confirm ownership before installation). Values are case-sensitive strings. Quote booleans and numbers in YAML. [Kubernetes limits values to 63 characters](https://kubernetes.io/docs/concepts/overview/working-with-objects/labels/#syntax-and-character-set). No topology or JSON in labels.

| Suffix | Allowed values | Meaning |
|---|---|---|
| `node-type` | Lowercase alphanumeric slug with interior hyphens, 1–63 characters | Administrator-defined interchangeable hardware class, e.g. `h200-8`. |
| `fabric-group` | Same slug rules | One all-to-all domain, e.g. `roce-a`. One active group per node in this version. |
| `transport` | `ib`, `roce` | One transport per group. |
| `connectivity` | `all-to-all`, `failed`, `unknown` | Effective reachability of the group. |
| `gpudirect-rdma` | `true`, `false`, `unknown` | Effective capability, not proof of a benchmark. |
| `nvlink` | `full`, `partial`, `none`, `unknown` | Observed connectivity among participating GPUs, not bandwidth. |
| `eligible` | `true`, `false` | Final membership for the declared workload class. Missing means not selectable. |

Generated distributed selectors require `node-type`, `fabric-group` and `eligible=true`. For `none`, omit fabric constraints and require a selector that identifies exactly the approved class. Do not create a fictitious fabric. The publisher checks class requirements before enabling membership. A multi-node request needs at least two distinct eligible nodes. A node type alone is not a fabric boundary.

## 5. Central report and evolution

Store `report.json` in one proposed ConfigMap, `rhaii-validation/hardware-inventory`. Keep it separate from existing validator results. ConfigIQ receives only the catalog projection, not access to raw reports. The [1 MiB limit](https://kubernetes.io/docs/concepts/configuration/configmap/) applies; defer partitioning. Surface publication failure instead of silently truncating.

```json
{
  "apiVersion": "inventory.rhaii.io/v1alpha1",
  "kind": "HardwareInventory",
  "observedAt": "2026-12-16T12:00:00Z",
  "groups": [{
    "name": "roce-a",
    "transport": "roce",
    "connectivity": "all-to-all",
    "evidence": "declared"
  }],
  "nodes": [{
    "uid": "example-node-uid",
    "observedAt": "2026-12-16T12:00:00Z",
    "nodeType": "h200-8",
    "fabricGroup": "roce-a",
    "eligible": true,
    "registration": "dma-buf",
    "mofed": "present",
    "gpudirectRDMA": true,
    "evidence": "declared",
    "nvlink": "full",
    "ports": ["mlx5_0/1", "mlx5_1/1"]
  }]
}
```

Illustrative single record, not a complete distributed deployment. Group names and node UIDs must be unique. Resolve each assigned `fabricGroup` against `groups[].name`; derive the transport and connectivity labels from that group. Reject incompatible group assignments for distributed classes. These cross-record checks belong to the publisher.

### Approval and publication

1. Rerun after cluster changes. Use a timestamp for observation time and a content hash for the revision. Hash normalized decision inputs, including profile requirements, membership, participating ports, effective capabilities, declarations, selectors and bindings. Exclude refresh timestamps and incidental ordering.
2. Require administrator approval for initial publication and material changes only. An unchanged rerun refreshes timestamps without a new approval. A known failure immediately suppresses affected classes; do not wait for approval to stop advertising them.
3. Suppress affected classes before changing membership. Publish the approved report and reconcile labels, including removal of obsolete membership. Verify the resulting selectors and revision before exposing the new catalog entries.
4. On partial failure or revision mismatch, keep affected entries unavailable and report the reason. Unaffected classes remain usable. Reject stale reviews. Resume after a successful reconciliation. No TTL, continuous watcher or automatic rollback to stale membership.

**Schema follow-up:** the draft JSON Schema still requires fabric membership on every node and covers only the initial effective evidence fields. Before implementation, reconcile optional fabric membership, separate evidence records, revision metadata and managed versus static selector validation with this design.

Keep `apiVersion`, `kind`, names, field types and semantics stable. Omitted optional evidence means unavailable, not false or zero. Readers ignore unknown optional fields, reject unknown major/schema versions and never infer eligibility from unfamiliar states. Add optional fields compatibly; use a new version for required fields, changed meanings or incompatible enum changes. Keep provider-specific observations out of the ConfigIQ contract.
