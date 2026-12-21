# R8 · Proposed inventory and adaptation API contracts

**17 December 2026 · Design review only · Unfrozen.** Baseline: `09ef52e`.
This proposes `hardware.inference.openshift.io/v1alpha1` for nine logical documents and reserves
one kind. Confirm API group ownership before publication. The
[two-kind draft](../hardware-inventory-v1alpha1.schema.json) remains unchanged.
These are library inputs and outputs, usable as static files, not installed
CRDs, endpoints or a requirement to run a service.

The important distinction is **which question a revision answers**:

1. Can every selected node stand in for every other under a class guarantee?
2. Can one pinned configuration use that class, in this project, with these bindings?
3. Is the exact object the caller reviewed still the object they can submit?

A published class can fail question 2. A compatible result cannot answer question 3
by itself. None promises idle devices, successful admission or inference.
See the [architecture](../distributed-inference-inventory.md), [existing contract](../hardware-inventory-contract.md)
and [R7 classification cases](r7-hardware-classification.md).

## Authority and visibility

| Kind | Producer and authority | Maximum intended audience |
|---|---|---|
| `HardwareInventory` | Trusted importer/publisher; observations, derived state and provenance | Cluster inventory administrators and trusted resolver |
| `HardwareProfile` | Hardware curator; approved local requirements | Private resolver and reviewers |
| `NetworkProfile` | Network curator; approved capability requirements | Private resolver and reviewers |
| `FabricGroup` | Fabric administrator; membership, participating endpoints and declaration | Private resolver and reviewers |
| `DeploymentProfile` | Site administrator approves authored or discovery-proposed mapping | Private resolver and authorized binding reviewers |
| `NodeTypeCatalog` | Publisher; approved projection only | Authorized Playbooks and ConfigIQ consumers, without Node LIST |
| `CompatibilityResult` | Matcher; one sanitized decision per candidate | Authorized requesting consumer, scoped to evaluation |
| `ManifestAdaptationRequest` | Authorized caller selects source, target and approved choices | Caller and trusted deployment adapter |
| `ManifestAdaptationResult` | Adapter; review object or refusal | Caller and authorized project reviewers |
| `ValidationReport` (reserved) | Future trusted active validator; measurements only | Private, no current input path |

Catalog access grants neither private profile access nor permission to deploy.
The deployment UI may obtain opaque revision pins from an authorized resolver;
they do not belong in catalog entries. ConfigIQ sizing sees only the catalog
projection. The handoff **to sizing** is model identity and explicit intent only,
even without a recipe. ConfigIQ collects SLOs; no hardware, recipe defaults,
bindings or benchmark targets travel in that handoff.

No credentials, Secret contents, bearer URLs, kubeconfigs or raw provider dumps
in **any** document, including embedded manifests, errors, diffs, extensions and
examples. Use approved local Secret names only. Reject unsafe source material
before persistence, logging, hashing for publication or echoing it; never return
a redacted substitute as the exact deployable object. Use allowlisted projections
and generated explanations, not arbitrary upstream strings. Keep UIDs, PCI,
addresses, device IDs, claim status, approver identities and evidence private.
Only disclose site references needed in the authorized project review.

## Wire conventions and local validation

Below, fields are required unless suffixed `?`. `{}` describes an object,
`[T]` an array (possibly empty), `[T]+` a nonempty array, `|` alternatives.
Literal alternatives are case-sensitive strings. Examples are YAML views of
JSON **fragments**, with envelope fields omitted where noted; `$…` stands for
a distinct full digest, not a legal digest literal. Examples are synthetic
unless explicitly attributed.

- Every root has `apiVersion` (exact string above) and `kind` (exact table
  name). Definitions and inventory have `metadata:{name:Slug,revision:Hash}`
  and `spec` as below. Catalog, request and results specify their own roots.
  Reject duplicate map keys, ambiguous YAML conversions, multiple documents
  per input, null in place of absence, wrong scalar types and invalid unions.
- `S` = nonempty string, `Slug` = 1–63 lowercase alphanumeric with internal
  hyphens, `ID` = opaque nonempty string, `Time` = validated RFC 3339 UTC,
  `Hash` = `sha256:` and 64 lowercase hex digits. `N` = nonnegative JSON safe
  integer, `P` = positive such integer, `B` = boolean. Use integer bytes,
  CPU millicores and decimal Mb/s unless explicitly qualified. Never round a
  minimum down. Preserve units of original evidence. Missing is unavailable,
  never implicitly zero, false, `none` or successful.
- `Ref={name:Slug,revision:Hash}`; the field fixes the expected kind.
  `Local={name:S,revision:Hash}` names a Kubernetes object in the target
  namespace; apply its native name grammar, no namespace override.
  `Selector` = nonempty map of valid Kubernetes label keys to **nonempty**
  valid string values ≤63 characters, equality AND only. Use the existing
  [reserved label vocabulary](../hardware-inventory-contract.md#4-administrator-label-matrix);
  quote `"true"` and numeric label values. Never parse class names.
- Check scalar ranges, mutually exclusive branches and required fields at
  decode. Check local keys, list uniqueness by identity, graph edges, hashes,
  policy and effective Kubernetes behavior separately. A syntax pass confers
  no trust. Readers can ignore unfamiliar optional descriptive fields; writers
  emit only defined fields. No unknown field may authorize a mutation or
  relax a requirement. Reject unknown control inputs, versions, discriminators
  and decision-bearing enum values rather than defaulting to a passing case.

## 1. HardwareInventory — private effective snapshot

`spec={cluster:ID,observedAt:Time,nodes:[Node],offers:[Offer],evidence:[Evidence],conflicts:[Conflict],classes:[Class]}`.
Empty lists are legal for partial captures. This is a normalized decision
view, not a requirement that [R5's proposed RHAII snapshot](r5-passive-inventory.md)
use this encoding. Keep lossless source records separately under restricted
access. No consumer starts discovery, reserves devices or launches a test.

| Record | Fields and local constraints |
|---|---|
| `Node` | `uid:ID, name?:S, observedAt:Time, views:[View], fabricGroupRef?:Ref`. Unique UID, at most one assignment. No global `eligible` bit. |
| `View` | `scope:guest\|physical-host\|pod\|unknown, id:ID, evidenceIds:[ID]+, arch?:S, allocatableMilliCPU?:N, allocatableBytes?:N, devices:[Device], ports:[Port], peers:[Peer], paths:[Path]`. Separate pod/network namespace views by ID. |
| `Device` | `id:ID, type:gpu\|partition\|nic\|pf\|vf\|unknown, evidenceIds:[ID]+, bdf?:S, uuid?:ID, parentId?:ID, vfIndex?:N, vendor?:S, model?:S, variant?:S, nominalClass?:S, capacityBytes?:P, partition?:S, sharing?:S, numa?:N, cpuIds?:[N], ancestry?:[S]`. Parent required for resolved child identity; ordered PCI ancestry, never a guessed root. |
| `Port` | `id:ID, deviceId:ID, hca?:ID, number:P, evidenceIds:[ID]+, layer?:ethernet\|ib, state?:up\|down\|unknown, rdma?:B, speedMbps?:P, activeMtuBytes?:P, pKeys?:[S], interfaces?:[{name:S,mtuBytes?:P,gids?:[{index:N,type:S}]}]`. Keep siblings, down ports and ambiguous netdev joins. |
| `Peer` / `Path` | Peer: `fromGpu:ID,toGpu:ID,link:nvlink\|nvswitch\|absent\|unknown,evidenceIds:[ID]+`. Path: `gpu:ID,port:ID,locality?:same-numa\|remote\|unknown,registration:dma-buf\|peermem\|unknown,mofed:present\|absent\|unknown,compatibleOfed?:B,peermemLoaded?:B,gpudirectRDMA:expected\|declared\|validated\|disabled\|unsupported\|failed\|unknown,evidenceIds:[ID]+`. Keep tied paths; absence of a cell is not a negative observation. |
| `Offer` | `id:ID, nodeUids:[ID], unit:Unit, backing:[ID], evidenceIds:[ID]+, quantity?:N`, plus exactly one `extendedKey:S` or `dra:{driver:S,pool:S,generation:N,device:S}`. Backing IDs are scoped inventory entities; empty means unresolved, not zero hardware. One shared offer across applicable nodes. |
| `Evidence` | `id:ID, source:S, sourceRevision:S, observedAt:Time, scope:S, subject:ID, field:S, basis:observed\|declared\|measured\|derived, status:complete\|empty\|partial\|absent\|denied\|error\|stale\|ambiguous, value?:S\|N\|B, unit?:S, coverage?:[ID], reason?:Slug, inputIds?:[ID]+`. One typed assertion per fact; source-record IDs for matrix data. Derived facts require inputs. Denial/error has no asserted value. |
| `Conflict` | `id:ID, subject:ID, field:S, evidenceIds:[ID]+, affectedClasses:[Slug]`. At least two distinct assertions; relevance to a role determined at match time. |
| `Class` | `name:Slug, nodeUids:[ID]+, selector:Selector, selectorMode:static\|managed, hardwareProfileRef:Ref, networkProfileRef:Ref, fabricGroupRef?:Ref, state:candidate\|approved\|withheld, revision:Hash, evidenceIds:[ID]+`. Private publication unit; deployment mappings can vary by project. |

For example, one evidence row from a **synthetic** replay of the reported
capacity (the capture time and source revision here are illustrative):

```yaml
id: e7
source: gpu-slice
sourceRevision: generation-9
observedAt: "2026-12-17T12:00:00Z"
scope: guest
subject: vm-a-gpu-0
field: capacity
basis: observed
status: complete
value: 143771
unit: MiB
```

## 2–3. Reusable requirements

**HardwareProfile.spec** requires `accelerator:{vendor:S,model:S,variant:S,physicalCount:P,nominalClass?:S}`,
`interconnect:S`; `arch?:S` and `peers?:full-nvlink|unconstrained` provide additional constraints.
Match exact physical count, form factor and interconnect. Playbooks GPU memory is nominal metadata, not a minimum. Only whole dedicated GPUs are supported. Detect partitioning,
time-slicing and MPS in inventory, reject them for deployment, and report
unverified exclusivity as unknown. Read CPU and memory requests from the
selected platform recipe per role, not from duplicate mandatory host floors.
This adapter kind is independent of RHOAI HardwareProfile.

**Agreed provider boundary:** use the [optional AISimulate SDK or offline reference provider](../hardware-inventory-contract.md#accelerator-reference-catalog) behind the resolver. Provider identifiers are provenance, not required consumer inputs. A later move to `configiq-py` must preserve normalized facts and matching behavior. Test the same pinned reference through both providers, including ambiguous aliases, missing systems and nominal memory discrepancies.

```yaml
accelerator: {vendor: NVIDIA, model: H200, variant: SXM, nominalClass: "141 GB", physicalCount: 8}
interconnect: nvlink
peers: full-nvlink
arch: x86_64
```

**NetworkProfile.spec** is either exactly `{transport: none}` or
`{transport:roce|ib,adapter?:{vendor:S,model:S,variant:S},portsPerNode:P,portsPerAdapter?:P,rdma:true,gpudirect?:required|unconstrained,locality?:paired|same-numa|unconstrained,referenceMbps:P,roceVersion?:1|2}`.
Keep [rate provenance](../hardware-inventory-contract.md#link-rate-provenance)
explicit. The draft `Port.speedMbps` represents an observation, not an
advertised line rate or a measured throughput sample. The CLI uses
`observedMbps` for new observations and accepts the original input spelling.
The interim directional measurement file is not a released `ValidationReport`.

`roceVersion` is an integer only for RoCE. Multi-node recipes must supply the
[reference network fields](r9-hierarchical-playbooks-profiles.md), converting
decimal Gb/s to Mb/s per port. The reference rate is required, but comparison
is advisory. Card layout is separate from participating port count. MTU and
GID selection are deferred site checks. `none` is not a fallback for missing
multi-node evidence.

`portsPerNode` requires [exact participating port coverage](../hardware-inventory-contract.md#exact-participating-port-count) on each node. A known difference in either direction blocks adaptation. Alternative port layouts are deferred.

```yaml
transport: roce
adapter: {vendor: example, model: X, variant: single-port}
portsPerNode: 8
portsPerAdapter: 1
rdma: true
gpudirect: required
locality: unconstrained
roceVersion: 2
referenceMbps: 400000
```

This example is **not** a recovered Kimi NIC specification. An incomplete
source requirement stays unresolved in the matcher; do not manufacture a
complete target profile and use it as proof of the reference.

## 4. FabricGroup — one reachability domain

`spec={transport:ib|roce,selector:Selector,members:[{uid:ID,ports:{Slot:ID}}]+,declaration?:{allToAll:B,by:ID,at:Time},connectivity:all-to-all|failed|unknown,basis:declared|validated|failed|unknown,evidenceIds:[ID]}`.
`Slot` is a logical Slug, not an HCA ordinal. Each nonempty map resolves
slots to distinct private port IDs on that UID. Permit only all-to-all with
declared/validated, failed with failed, unknown with unknown. For example:

```yaml
transport: ib
selector: {example.org/island: west}
members:
  - {uid: a, ports: {p0: a-port-2}}
  - {uid: b, ports: {p0: b-port-1}}
declaration: {allToAll: true, by: fabric-admin, at: "2026-12-17T12:00:00Z"}
connectivity: all-to-all
basis: declared
evidenceIds: [west-attestation]
```

The selector is a membership input, not the placement selector. Resolve all
groups against the same current UID set before publishing any. Reject overlap,
including outside a requested workload subset. No first match, implicit
subgroup or multiple groups per UID. Check every ordered pair of different
members and every participating source × destination port, excluding management:
`n(n−1)p²` for uniform `p`. No vacuous validation of a singleton. Accept an
explicit all-to-all guarantee initially; incomplete tests alone give unknown.
One applicable failure invalidates the **entire** group even with a declaration.
Only complete matching evidence validates it. A declaration withdrawn or
explicitly negative cannot authorize use. Same rail, subnet or switch is insufficient.

## 5. DeploymentProfile — approved site substitution

`spec={nodeType:Slug,project:S,hardwareProfileRef:Ref,networkProfileRef:Ref,fabricGroupRef?:Ref,sourceRevision:Hash,bindings:[Binding]+,choices?:[Choice]}`.
Use a Kubernetes namespace for `project`. Propose one source requirement bundle
per mapping initially; `sourceRevision` pins the source and its interpreted
requirements. No copied selector, CPU overrides or rendering scripts.

| Record | Proposed fields |
|---|---|
| `Binding` | `role:aggregate\|leader\|worker\|prefill\|decode,container:S,wholeNode:B,allocations:[Allocation]+,attachments?:[Attachment]+,selectionWriter?:service\|admission\|prepare,exclusivePorts?:B,ibPartition?:S`. One binding per required role, one named serving container per role initially. `selectionWriter` iff attachments present. |
| `Allocation` | `id:Slug,unit:Unit,count:P,covers:gpu\|network\|both,slots?:[Slot]+`, plus exactly one `extended:{key:S,writer:manifest\|admission}` or `claim:{alias:Slug,template:Local,request:S}`. `Unit=gpu\|rdma-share\|vf\|netdev\|pair`; `both` iff pair. Use a valid Kubernetes extended key, never CPU/memory. |
| `Attachment` | `allocation:Slug,slot:Slot,nad:Local,interface:S,gidIndex?:N`. Ordered; unique Linux interface names per pod. Repeated NADs allowed. Each links to one network-bearing allocation. |
| `Choice` | `id:Slug,type:storage\|secret-ref\|tolerations\|mirror,revision:Hash`. Resolve only to an approved, typed site substitution: equivalent checkpoint location, local Secret name, exact toleration list or mirror preserving image digest. Never caller-supplied patches. Secret reference revision covers the reference policy, not secret data. |

Complete GPU-only `spec` fragment:

```yaml
nodeType: local-h200
project: chat
hardwareProfileRef: {name: h200-8, revision: $hardware}
networkProfileRef: {name: local, revision: $none}
sourceRevision: $aggregate
bindings:
  - role: aggregate
    container: main
    wholeNode: true
    allocations:
      - {id: cards, unit: gpu, count: 8, covers: gpu, extended: {key: nvidia.com/gpu, writer: manifest}}
```

Janus-style **excerpt** for one role, in addition to `cards` above:

```yaml
# Second allocations[] entry
id: verbs
unit: rdma-share
count: 1
covers: network
slots: [p0, p1, p2, p3, p4, p5, p6, p7]
extended: {key: nvidia.com/roce, writer: manifest}
```

For both `leader` and `worker`, require `wholeNode: true`,
`selectionWriter: service` and eight entries like
`{allocation: verbs, slot: p0, nad: {name: dhcp-host-device-port-1, revision: $nad1}, interface: rail0, gidIndex: 3}`
through `p7` / `-8` / `rail7`. One share is a site decision, not a default.

## 6. NodeTypeCatalog — minimal projection

Root `metadata:{revision:Hash},nodeTypes:[{name:Slug,nodeSelector:Selector,infrastructure?:{provider:Slug,instanceType?:S,virtualization?:virtual-machine|physical-host}}]`.
The [infrastructure extension](../shared-inventory.md#optional-infrastructure-metadata)
is opt-in and informational. Only `name` and `nodeSelector` are required.
Unique names. No entry annotations, profile refs, device counts, availability,
evidence, reasons or bindings. An authorized successful empty list means no
published classes. A failed lookup is not an empty list.

```yaml
apiVersion: hardware.inference.openshift.io/v1alpha1
kind: NodeTypeCatalog
metadata: {revision: $catalog}
nodeTypes:
  - name: local-h200
    nodeSelector: {inventory.rhaii.io/node-type: h200-8, inventory.rhaii.io/eligible: "true"}
```

For managed classes require `node-type` and `eligible="true"`; additionally
require `fabric-group` for distributed RDMA. For `none` omit fabric constraints,
group reference, network allocations and RDMA attachments. A node may retain
its independently valid fabric membership. A trusted static selector such as
`{node.kubernetes.io/instance-type: gx3d-160x1792x8h200}` needs no new labels.
In either mode the actual selected UIDs must equal the approved nonempty set,
including after removing any fabric term. If labels cannot express that set,
withhold the entry. Preserve every approved selector term on each role,
then AND any recipe and caller constraints under the
[placement boundary](../hardware-inventory-contract.md#placement-boundary).
Pin the effective membership separately from the class decision.

## 7. CompatibilityResult — scoped, explainable refusal

Root `nodeType:Slug,evaluatedRevision:Hash,decision:unsupported|incompatible|indeterminate|compatible_with_warnings|compatible,reasons:[Reason],conflicts:[VisibleConflict]`.
`evaluatedRevision` identifies the normalized evaluation inputs, including
known gaps if resolution stopped early. It is not a newly granted approval.

- `Reason={role:Role|all,field:S,code:S,severity:error|warning,message:S,expected?:S|N|B,observed?:S|N|B}`.
  `Role` uses the binding vocabulary. `field` is a stable logical path, not
  a private object key. `reasons` includes all warnings, no parallel warning
  stream. Safe values only; no UI instructions, retries or suggested actions.
- `VisibleConflict={role:Role|all,field:S,summary:S,blocking:B}`. Summarize both
  claims where safe. Every blocking conflict has a corresponding error;
  nonblocking conflicts stay visible at class summary and role detail, even
  on success. Never expose private evidence IDs.

| Proposed effect | Codes (errors unless stated) |
|---|---|
| Unsupported representation | `unsupported_layout`, `untested_nvlink_domains`, `unsupported_binding`, `unsupported_renderer` |
| Known difference | `accelerator_variant`, `partition_mode`, `sharing_mode`, `gpu_interconnect`, `architecture`, `gpus_per_node`, `network_adapter`, `port_layout`, `transport`, `rdma_capability`, `fabric_connectivity`, `locality`, `runtime_version`, `platform_version`, `precision`, `checkpoint`, `policy_mismatch` |
| Known structural shortfall or invalid allocation | `insufficient_nodes`, `insufficient_gpus`, `insufficient_cpu`, `insufficient_memory`, `insufficient_network_units`, `port_exclusivity`, `duplicate_writer` → incompatible |
| Cannot establish eligibility | `missing_evidence`, `conflicting_evidence`, `provider_unavailable`, `missing_binding`, `missing_storage`, `unapproved_revision`, `stale_revision`, `publication_incomplete` → indeterminate |
| Advisory only | `network_speed_below_reference`, `network_speed_unknown`, `nonblocking_conflict` |

Collect independent findings even after a blocker; don't cascade missing
facts into invented mismatches. Summary order: `unsupported`, `incompatible`, `indeterminate`,
`compatible_with_warnings`, `compatible`. Use the last state only with no warnings or errors. Keep warnings alongside errors.
Order deterministically by effect, role, field and code. A known failed path
plus contradictory declaration yields `fabric_connectivity` and a visible
conflict, not just uncertainty.

```yaml
nodeType: h200-west
evaluatedRevision: $evaluation
decision: indeterminate
reasons:
  - {role: worker, field: network.attachments, code: missing_binding, severity: error, expected: 8, observed: 7, message: "One required RoCE interface has no approved project attachment."}
conflicts: []
```

Malformed input, unsupported document version, caller authorization denial,
unknown catalog key and lookup service failure are separate boundary errors
(`invalid_document`, `unsupported_version`, `forbidden`, `not_found`,
`lookup_failed`), never compatibility or empty results. An authorized
evaluation can report missing provider evidence; denial of the caller's
required operation is always an authorization error. Never leak existence
through error details. A previously pinned entry now withdrawn fails stale
review, not an implicit selection of another class.

## 8–9. Manifest adaptation — one source, one review

**ManifestAdaptationRequest** root:

| Field | Type and constraints |
|---|---|
| `source` | Exactly one tagged branch below. Resolve from trusted immutable inputs, not an arbitrary URL. |
| `nodeType`, `catalogRevision`, `profileRef`, `classRevision` | `Slug,Hash,Ref,Hash` respectively. `profileRef` pins DeploymentProfile. |
| `project`, `name` | Kubernetes namespace and valid target service name. Cluster comes from the authenticated resolver context. |
| `target` | `{nodes:P,gpusPerNode:P}` explicit requested footprint for this uniform layout, not available pool size. Unsupported heterogeneous footprints require a later representation. |
| `choices?` | `[Slug]+` approved choice IDs, unique, at most one per type. |

`source` is either:

- `{type:playbooks,recipe:S,commit:S,platform:S,artifactDigest:Hash,requirementsRevision:Hash}`
  with full immutable Git object ID, exact rendered platform bytes and pinned
  owner requirements including overrides and any reviewed supplement; or
- `{type:configiq,resultDigest:Hash,row:S,engineDigest:Hash,rendererRevision:Hash,platform:S,requirementsRevision:Hash}`.
  Pin the exact evaluation response and JSON Pointer to one returned engine
  row, simulator/system/workload/objective provenance and field sources.
  Require a supported renderer and unambiguous model URI, weights, roles,
  runtime and topology. Missing engine is missing evidence; unsupported PP2
  on the [reviewed target](r4-arguments.md) is `unsupported_layout`. Do not
  turn requested values into evaluated ones or combine rows.

```yaml
source:
  type: playbooks
  recipe: kimi-k3/h200-x8-pp2-tp8-8k1k
  commit: 71f55b0b5dbc51fface35740fcde21e7924fdc2f
  platform: rhoai-3.6
  artifactDigest: sha256:ca1c4d32c24f5dd034981d0533c51af0df6d02c4e7bbee9ada60e14f840b8861
  requirementsRevision: $requirements
nodeType: h200-west
catalogRevision: $catalog
classRevision: $class
profileRef: {name: kimi-shared, revision: $mapping}
project: kimi-k3
name: kimi-k3-vllm-h200-pp2-tp8
target: {nodes: 2, gpusPerNode: 8}
```

**ManifestAdaptationResult** root `compatibility:CompatibilityResult`
(full nested document), `inputs:{request:Hash,source:Hash,catalog:Hash,class:Hash,profile:Hash,dependencies?:Hash}`,
`manifest?:object,manifestDigest?:Hash,diff?:[Change]`. Echo requested pins
on refusal, not purported successful resolutions. `dependencies` is required
on success and pins the effective resolved bundle, including renderer,
controller defaults, preset, image, site choices and approval scope.
`source` hashes the selected source branch; the byte digest remains distinct.

Require **all three** output fields for `compatible` and `compatible_with_warnings`; otherwise omit all three,
including partial previews. `manifest` is the exact single Kubernetes object
for review; hash its canonical JSON, preserving list order and scalar types.
`Change={op:add|remove|replace,path:S,before?:JSON,after?:JSON}` uses escaped
RFC 6901 pointers against the successive object states. Require only `after`
for add, only `before` for remove, both for replace. Record all field edits,
including deletions; an unchanged success has `diff: []`. Resolve containers
by unique name before deriving indexes. Replay on the pinned baseline
(approved renderer output for ConfigIQ) must reproduce the object and digest.

Example success **diff excerpt** (see [full expected object](../../fixtures/kimi-k3/rhoai-3.6/janus-shared-rdma.yaml)):

```yaml
diff:
  - {op: add, path: /metadata/namespace, after: kimi-k3}
  - {op: remove, path: /spec/template/containers/0/resources/requests/composite.dra.io~1gpu-nic-pair, before: "8"}
  - {op: add, path: /spec/template/containers/0/resources/requests/nvidia.com~1gpu, after: "8"}
  - {op: add, path: /spec/template/containers/0/resources/requests/nvidia.com~1roce, after: "1"}
```

Allowed mutations are name/project, exact placement, approved resources,
claims, attachments and typed site choices only. Preserve source checkpoint,
served identity, image digest, precision, role arguments, environment,
parallelism, replicas, routing, probes, security and CPU/memory. No patch
language, cross-source reconciliation or flag repair. See [R4 scope](r4-reconciliation.md).
The dashboard owns strict server dry-run, explicit confirmation, creation as
caller and status. Bind confirmation to caller, cluster, namespace, name,
all input pins, evaluation and manifest digest; reauthorize and recompute
at review and submit. Any material drift invalidates confirmation. Never
overwrite a service or equate parent dry-run with child admission.

## Reserved: ValidationReport

Reserve the kind only; reject it as an active document in this version.
A possible future `metadata:{name:Slug,revision:Hash},spec:{cluster:ID,subjectRevision:Hash,run:ID,toolRevision:S,startedAt:Time,finishedAt:Time,transport:roce|ib,checks:[Check]+}`
would use `Check={from:Endpoint,to:Endpoint,buffer:host|gpu,bytes:P,outcome:pass|fail|unknown,reason?:Slug}`,
`Endpoint={uid:ID,port:ID,gpu?:ID}`. Example check:
`{from: {uid: a, port: a0}, to: {uid: b, port: b1}, buffer: host, bytes: 4096, outcome: pass}`.
Require GPU IDs at both ends for GPU buffers, matching endpoint/stack and
configuration revision, direction, units, versions and coverage before use.
No approvals, performance claims or automatic probes. Existing trusted
measurement imports can contribute evidence independently of this future kind.

## Resolution and semantic checks (outside syntax)

1. **Pin the graph.** Resolve `(cluster, kind, name, revision)` exactly once
   in a consistent snapshot, plus project for local resources. Verify actual
   content, scope, approval and current object identity, not just a name or
   resourceVersion. Reject cycles, duplicate identities, ambiguous joins,
   stale or dangling pins. No latest, fallback project or silent provider
   substitution. Class and deployment refs must agree; `spec.nodeType` joins
   exactly one catalog entry. Stage private candidates before catalog emission
   to avoid circular publication. Require a matching group for distributed
   RDMA; propose requiring one for all RDMA mappings in this first version.
2. **Determine facts by authority.** RHAII/local observation for device identity,
   peers and topology; Node status for allocatable; GPU Operator for effective
   sharing; network policies plus device state for pool composition; NAD and
   CNI for attachment intent; administrators for equivalence and membership;
   matching measurements for behavior. Join cluster + current UID + scope +
   canonical PCI function, corroborate UUID, PF/VF and HCA/port. Never join
   by hostname, ordinal or root alone. Preserve absent, empty, denied, stale,
   partial and conflicting separately. Compare same subject, scope, time
   applicability, quantity and units. No majority vote or newest-wins.
3. **Prove membership on every selected node.** Check profiles, every peer
   path for full NVLink/NVSwitch, active participating links, exact group
   and selector closure. Unknown peer coverage is not absence. Disputed
   required facts withhold dependent classes or mappings only; disclose
   unrelated conflicts too. Guest evidence cannot certify physical wiring.
4. **Evaluate GPUDirect per required path.** DMA-BUF requires confirmed
   running MOFED (inbox-only unsupported, unknown withheld); peer memory
   independently requires compatible OFED and loaded `nvidia_peermem`.
   Unknown registration cannot pass. Explicit disable, unsupported stack
   or known matching failure blocks even against a positive declaration.
   Conflicting negative observations cannot be overridden by declaration.
   On a supported stack, matching GPU-buffer success can validate, positive
   declaration can cover incomplete passive data, passive support alone
   gives expected, otherwise unknown. Keep all bases separately. Neither
   module names nor `NCCL_DMABUF_ENABLE=0` prove the stack.
5. **Resolve offers only as needed.** No mandatory DRA, RHAII service, LLDP,
   Topograph, composite, dashboard or live cluster client. For DRA group by
   driver/pool before node filtering, require complete highest generation,
   consistent slice count and unique devices; dispatch by `spec.driver`.
   Resolve scope, DeviceClass, claim template and every allowed allocation
   outcome. Join actual results by claim consumer, request, driver, pool and
   device. Never sum overlapping offers, clone shared capacity, count pair
   children twice or assume uncoordinated allocators exclude each other.
6. **Check roles jointly.** Derive actual multiplicity, ranks, distinct nodes,
   per-pod demand, sidecars, overhead, tolerations, rollout overlap and
   exclusivity from the selected source and effective platform. Check
   per-node and per-port feasibility concurrently, not cluster totals.
   Enforce every possible landing site's guarantees. Separate structural
   fit from availability, quota, cache readability and operational gates.
   Verify storage, project policy and resolved presets (project before
   system in [R2](r2-kserve.md)). Do not infer capability from API version.
7. **One charge and one attachment writer.** Per pod/container/key emit
   equal positive requests and limits or verify admission supplies both,
   never both writers. Explicit claims require Pod alias/template and named
   container consumer; never charge covered demand again. Verify translation
   for synthetic composite keys. For approved `compositeRoce` the driver
   owns preparation: request the pair only. For shared and SR-IOV/Multus
   require project-local NADs for every participating interface. Verify NAD content,
   CNI/IPAM/routing, device mapping and prerequisites there. For IB
   verify its own partition, exposure and transport. Other native-only RoCE
   strategies are unsupported. One shared service annotation requires identical ordered
   lists; never union unequal roles. Verify prepare-time writers separately.
8. **Check units, not key spelling.** Shared substitution requires a whole
   dedicated GPU pool, full NIC exposure and no mandatory fixed pairing.
   [Other NIC consumers](../hardware-inventory-contract.md#shared-rdma-versus-sr-iov)
   are a site responsibility. VF selections sum by container/key;
   require distinct VFs and proven port distribution. Eight arbitrary VFs
   from 64 do not guarantee eight ports. One per port is a proposed starting
   choice, not a default. See [R6 provider checks](r6-resource-providers.md).

## Revisions, scoped approval and publication

Propose SHA-256 over UTF-8 RFC 8785 canonical JSON after domain normalization.
Include version, kind, identity and applicable policy version. Normalize
quantities and sort keyed sets by stable identity; preserve meaningful order
(attachments, arguments, PCI ancestry, diff). Exclude own hash, approval
envelope, incidental order, refresh times and nonsemantic resource versions.
Use content-based evidence identities for hashing, not transient row IDs.
Retain timestamps and original source revisions for audit; changed applicability,
coverage, disagreement or effective state **is** material.

- Definition hashes cover content and pinned refs. The inventory hash covers
  the normalized snapshot, not vice versa: group members reference UID/port
  identities, not the inventory hash. Class hash includes cluster,
  requirements, exact selector and mode, UID set, participating endpoints,
  effective guarantees, declarations and relevant evidence/conflicts. Binding
  approval additionally pins class hash, project, source, profile, effective
  offers/policies, claims, NADs, writer behavior and exclusivity. Hash the
  resolved dependencies, not a mutable name. Never include a reverse reference
  to the resulting catalog in a class hash. `sourceRevision` is the same
  normalized source-branch hash as `inputs.source`, including the pinned
  requirements. `inputs.request` hashes the complete request. Compute
  `evaluatedRevision` over the request or equivalent match inputs, resolved
  dependency hashes, missing-input states and matcher policy revision, never
  the result text. Resolve evidence IDs within the private snapshot and verify
  them against the referenced subject, not just an ID string.
- Keep private approval records outside the public documents:
  `{scope:class|binding,cluster:ID,subject:Hash,project?:S,by:ID,at:Time,evidenceRevision:Hash,state:approved|revoked}`.
  Require project for binding only. Verify administrative authority in trusted
  storage; self-asserted metadata is insufficient. Require initial and material
  change approval, including discovered proposals. A successful test grants
  none. Timestamp refresh alone retains approval. A new UID, changed sharing,
  declaration, writer or NAD config under the same name does not.
- Suppress affected classes **before** membership changes and immediately on
  known guarantee failure or revocation. A missing project NAD blocks that
  binding, not unrelated users of the hardware. Stage approved inventory in
  `rhaii-validation/hardware-inventory`, key `report.json`; fail visibly on
  the 1 MiB ConfigMap limit, never truncate. Reconcile managed labels including
  obsolete membership, then read back report, revision and selector closure.
  Static mode verifies without label writes. Only then expose the catalog.
- Catalog hash covers the sorted visible projection and corresponding private
  class pins; a changed membership can change it with identical selector text.
  Compare the current catalog pin at review; propose fresh review on any catalog
  change while preserving unaffected class approvals. Partial publication
  withholds affected entries, reports failure and resumes only after verified
  reconciliation. No stale rollback, TTL, watcher or automatic refresh.

## Janus replay and unresolved R7 policy

[R3](r3-janus.md) predates provisioning. [R1's temporary NAD test](r1-multus.md)
passed 128 directed **host-buffer** paths. The [later live run](phase-0-janus.md)
used the persistent NADs and the [hand-edited fixture](../../fixtures/kimi-k3/rhoai-3.6/README.md):
Ready in 24m 43s, HTTP 200, NCCL GDRDMA channels. The repeated worker port
warned and continued on that build. This proves that specific manual path,
not automatic classification, per-pair GPU validation, performance parity,
SR-IOV or IB qualification. Do not infer approval for another revision.

**Automatic replay of recorded facts: indeterminate**, even if the binding
is supplied. Generic H200 identification does not prove SXM; the complete
peer matrix and reference participating port count are missing. The source
has no comparable per-link baseline. No inferred 400→200 warning from a cloud
specification. [R7's synthetic K](r7-hardware-classification.md) adds assumptions
to exercise success; keep those out of the captured evidence.

### Decisions and remaining review

- GPU memory is descriptive. Keep SKU identity, observed capacity and simulation inputs separate. Do not introduce a GPU memory minimum.
- [Footprint and NVLink rules](../hardware-inventory-contract.md#recipe-fit-and-nvlink-domains) apply before binding. A split domain without matching performance evidence is `unsupported` with a visible explanation, not a warning-only success. Do not emit a TP8 manifest for that case.
- Confirm API group ownership. Review separate class/project binding pins, catalog-wide invalidation, local-only RDMA membership, evidence for incomplete legacy NIC requirements and mixed reference speeds before freezing.

## Draft migration and proposed offline contract tests

The two-kind `inventory.rhaii.io/v1alpha1` schema was an internal draft, not a release. Do not silently relabel its documents. Recreate examples against the new group and validate references, membership, evidence and approvals. Preserve historical inputs. Add optional descriptive fields compatibly; version incompatible changes to required fields, meanings, decision states or hashing rules.

Proposed fixture assertions, **not executed tests**:

| Boundary | Positive and negative oracles |
|---|---|
| HardwareInventory | Replay without providers, then add independent slices, composite and shadow claims: identical physical counts. Retain two VFs on one PF, sibling ports, unknown NUMA and ties. Reject stale UID reuse, partial latest pools and conflicting required UUIDs; no collection side effects. |
| HardwareProfile | Exact SXM/full matrix passes synthetic K; one NVL, MIG, shared GPU or absent required peer fails; missing peer unknown. Nominal GPU memory differences never create a minimum-memory refusal. |
| NetworkProfile | `none` with unknown RDMA passes; `none` plus RDMA fields invalid. Wrong adapter plus slower links retains mismatch and warning. Missing speed alone never supplies a missing port. |
| Port-count regression | Reference 8 × 200 Gbps vs target 4 × 400 Gbps → `incompatible` / `port_layout`, no manifest despite equal aggregate rate. Eight participating ports at 100 Gbps → warning only if all other checks pass. |
| FabricGroup | 128/128 matching paths vs 127 without declaration vs one failure despite declaration: validated, unknown, failed. Reject overlap and disjoint two-node composition. Host success cannot validate GPU buffers. |
| DeploymentProfile | Replay [R1 matrix](r1-adaptation-matrix.md): one share/eight NADs, per-port VFs, aggregate without coverage, exact 64-VF set and one-unit shortfall. Reject wrong project, duplicate writer, wrong container, residual limit, native-only RoCE, claim double charge and unequal service lists. |
| NodeTypeCatalog | Empty success distinct from denial/lookup failure. Reject duplicate names, booleans, empty or overbroad selectors. Managed `none` works without group. Assert exact projection and no private fields. |
| CompatibilityResult | Independent blockers in different orders give same summary and full reasons. Nonrequired locality conflict visible on compatible result. Busy nodes retain structural fit; one eligible node fails PP2. |
| ManifestAdaptationRequest | Accept one pinned source; reject mixed branches, mutable refs, unsafe input, arbitrary patches, missing engine, stale pins and unapproved choices at their respective layers. ConfigIQ PP2 never falls back to Playbooks. |
| ManifestAdaptationResult | Synthetic K diff replays to parsed Janus fixture; reverse restores reference. Check both roles, one replica TP8 × PP2, 16 GPUs, 2 shares, 16 selections, 64 CPUs, 1,024 GiB, unchanged flags/probes and no composite keys. Missing worker NAD yields no manifest, digest or diff. Tampering invalidates confirmation. |
| ValidationReport | Reserved kind rejected by active decoder. Future fixture: wrong endpoint, stale stack, duplicated direction, missing GPU IDs or host-only success cannot upgrade GPU evidence. |
| Lifecycle and privacy | Refresh/reorder preserves pins; swapping selection order, replacement UID, changed preset or NAD invalidates affected review. Simulate revocation, oversize report and partial label write. Assert no stale publication, unrelated class loss or sensitive values in any output/error. |

Use the [fixture byte hashes](../../fixtures/kimi-k3/rhoai-3.6/README.md) for
source integrity, not as canonical JSON digests. Actual admitted roles, network
assignments, transport, readiness and inference remain separate live gates.
