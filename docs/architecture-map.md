# Inference hardware adapter · Architecture and progress

**Last reviewed: 21 December 2026.** `adapter classes discover` now groups
nodes and allocation offers before recipe selection. Janus yielded one
two-node H200 candidate. [Catalog matching](classes.md#catalog-wide-matching)
is available in Python, the CLI and the local API.
**First-release storage: [versioned ConfigMaps](shared-inventory.md).**
The [Janus alpha 4 upgrade](research/janus-helm.md#alpha-4-resolver-upgrade)
retained the approved shared RoCE mapping for `h200-8-roce`. The
[project-specific resolver](shared-inventory.md#resolve-an-approved-binding-for-a-recipe)
passed restricted review after refresh. [One, two and eight composite pairs](research/janus-composite.md#multi-pair-results)
passed admission and device preparation in separate pods on one Janus worker.
Composite DRA is a lab integration. Validation status describes observed
behavior, not RHOAI or OpenShift product support.
The [P0 placement boundary](hardware-inventory-contract.md#placement-boundary)
includes equality selectors and required node affinity, released in [Alpha 5](publishing.md#alpha-5--20-december-2026)
and checked by read-only Janus matching and rendering.
The [adapter and passive collector images](publishing.md) are public packages
of this repository. Both retain their original verified digests.
Janus now uses the Alpha 5 chart with the updated collector pin and the
organization-hosted ConfigIQ reviewer. [CPU-only checks](research/README.md#current-handoff)
verified catalog reads and live manifest review. Refresh remains suspended.
The [enablement guide](enablement.md) covers GPU-only approval and two
implemented RoCE bindings. [Approval policy](enablement.md#approval-policy):
adding ordinary network information preserves GPU approvals; adopting
native or composite DRA requires planned reapproval of affected bindings.
Selective approval and the composite migration check are locally tested.
Next rehearse the [Alpha 5 upgrade](shared-inventory.md#upgrading-from-alpha-5).
Native claim rendering and IB publication remain pending.
See the [first-stage plan](first-stage.md).
Bare-metal testing is deferred until the owner confirms test access. See the
[current working notes](research/README.md#current-handoff) for evidence and limitations.

[Overview](#1-end-to-end-flow) · [Discovery](#2-hardware-discovery) ·
[Compatibility](#3-compatibility-and-adaptation) · [Consumers](#4-playbooks-and-configiq) ·
[Roadmap](#5-roadmap)

🟢 Implemented in the current worktrees · 🟡 Partial or needs confirmation ·
🔵 Planned · ⚪ External owner. Dashed arrows show planned connections.
Live results are identified separately. Green does not imply upstream release.

## 1. End-to-end flow

```mermaid
flowchart TB
    subgraph Inputs["Workload requirements"]
        PB["🟢 Playbooks recipe"]
        CI["🔵 ConfigIQ output"]
    end
    subgraph Site["Target cluster"]
        K["🟢 Kubernetes API<br/>Nodes, resources, policies, NADs"]
        R["🟢 Pinned RHAII fork collector<br/>GPU, NUMA, PCI, RDMA, drivers"]
        E["🟢 Scoped GPU-buffer results<br/>Separate from passive discovery"]
    end
    K --> D["🟢 Adapter discovery"]
    K --> Classes["🟢 Recipe-independent class candidates"]
    K --> Infra["🟢 Infrastructure provider + instance type"]
    Infra -->|Optional metadata only| Classes
    Infra -->|Reviewed provider| Shared
    R -->|Saved snapshots| Classes
    Classes --> ClassAPI["🟢 Python, CLI and GET /v1/classes"]
    ClassAPI -.-> AdminUI["🔵 Administrator UI"]
    AdminUI -.-> ClassReview["🟢 Local class approval and revocation"]
    Classes -->|CLI or Python| ClassReview
    ClassReview -->|Decision status| ClassAPI
    ClassReview --> MatchCatalog["🟢 Catalog-wide hardware screening"]
    Classes --> Shared["🟢 Shared inventory<br/>Janus class published"]
    Shared -->|Reviewer export| Snapshot["🟢 Portable approved capabilities"]
    Snapshot -->|Offline suggestions| MatchCatalog
    Shared -->|Live review| MatchCatalog
    Shared -.-> CI
    PB --> MatchCatalog
    DSC["⚪ Ready DataScienceCluster release"] --> Rank["🟢 Exact versions first<br/>Older minor versions with warnings"]
    MatchCatalog --> Rank
    Rank -->|Select recipe and project| Resolve["🟢 Resolve applied mapping"]
    Shared --> Resolve
    Resolve --> M
    R --> D
    E --> D
    PB --> D
    D --> C["🟢 Candidate binding"]
    C --> A["🟢 Administrator review<br/>Declarations and local approval"]
    A --> M["🟢 Compatibility engine"]
    PB --> M
    CI -.-> M
    M --> V["🟢 Decision, reasons and conflicts"]
    V -->|Eligible| Y["🟢 Adapted YAML and field changes"]
    V -->|Blocked| B["🟢 Reasons only"]
    Y --> L["🟢 CLI and local REST API"]
    L --> P["🟡 Playbooks preview"]
    PB -.-> Recipes["🔵 ConfigIQ plugin · Recipes"]
    L -.-> Recipes
    Recipes -.-> S["🔵 Dashboard submission<br/>Caller permissions"]
    S -.-> O["⚪ Native RHOAI lifecycle"]
```

**Where the working flow stops:** the core adapter returns a review result.
The [Phase 0 service](research/phase-0-janus.md) proved that a manually adapted
Kimi-K3 deployment could serve inference on Janus. It did not exercise a
dashboard submission path. The adapter itself does not require RHOAI or DRA.

## 2. Hardware discovery

```mermaid
flowchart TD
    Cluster["adapter classes discover"] --> Providers["GPU, shared RDMA, SR-IOV and composite offers"]
    Providers --> Group["Group by GPU and host shape; intersect offers"]
    Group --> Report["Shared Python class report"]
    Report --> CLI["adapter classes discover"]
    Report --> HTTP["GET /v1/classes"]
    Snapshots -->|Optional| Group
    Start["adapter discover + recipe and project"] --> Pool["Find one matching dedicated GPU pool"]
    Pool -->|Missing or ambiguous| Stop["Stop and explain"]
    Pool -->|Selected| Mode{"Evidence source?"}
    Mode -->|API only| Join["Join node and network facts"]
    Mode -->|Saved snapshots| Verify["Check scope, Node UIDs and membership"]
    Mode -->|Opt-in collection| Pod["Schedule one isolated pod per node"]
    Pod --> Read["Read sysfs, procfs and nvidia-smi"]
    Read --> Log["Read JSON log and verify identity"]
    Log --> Cleanup["Delete pod by UID and recheck Node"]
    Cleanup --> Verify
    Verify -->|Mismatch| Stop
    Verify -->|Match| Join
    Snapshots["Saved RHAII snapshots"] --> Verify
    Snapshots --> Local["🟢 adapter locality<br/>Offline GPU × port matrices"]
    Net["Resource pools and Multus NADs"] --> Join
    Join --> Facts["Derive domains, PCI mappings and observed rates"]
    Review["Optional stack review and path measurements"] --> Facts
    Active["GPU test records + pre-test pins"] --> Coverage["Distinct paths by registration"]
    Coverage --> Facts
    Facts --> Candidate["DiscoveredBinding YAML"]
    Candidate --> Inspect["adapter inventory"]
    Inspect -->|Missing evidence| Admin["Administrator verifies or corrects inputs"]
    Admin --> Start
    Inspect -->|Reviewed| Approve["adapter approve: pin revision locally"]
    Approve --> Recheck["Recheck live inventory before rendering"]
    Recheck -->|Revision changed| Inspect
    Recheck -->|Revision matches| Match["Evaluate compatibility"]
```

**Janus evidence:** two IBM Cloud H200 guests. The packaged collector ran
under `restricted-v2` without host networking, service-account tokens, host
mounts, `pods/exec` or GPU reservations. Replaying the saved snapshots
produced byte-identical candidate YAML. See [packaged collection](discovery.md#packaged-collection),
[permissions](permissions.md#packaged-collector) and [live results](research/r5-janus-live.md).

| Capability | Current evidence | Remaining question |
|---|---|---|
| 🟢 [Class discovery](classes.md) | [Janus](research/r5-janus-live.md#recipe-independent-class-discovery): eight composite endpoint matches per member, no extra GPUs counted | Up to eight pairs allocated live on one worker. SR-IOV capacity was tested with fixtures only. |
| 🟢 GPU and CPU topology | Per VM: 8 H200s, 56 directed NV18 links, one domain of 8, two NUMA domains | Compare against physical topology and split-domain hardware. |
| 🟢 RoCE discovery | 8 active Ethernet RDMA ports per VM; PCI-based NAD mapping works without host interface names | Interface-name bindings need additional visibility. |
| 🟡 Link speed | 400 Gb/s advertised, 200 Gb/s guest-reported, [386.11 Gb/s measured on one path](research/r5-janus-live.md#follow-up-single-port-bandwidth-measured) | [Why the VF reports 200](research/janus-vf-speed-discrepancy.md) remains unresolved. No extrapolation to other ports. |
| 🟢 [GPU–NIC locality](inventory.md#offline-gpu-to-port-locality) | [64 pairs per VM](research/r5-janus-live.md#offline-locality-replay): 32 same NUMA, eight shared roots and bridges | Physical comparison deferred. Guest paths do not guarantee placement. |
| 🟡 GPUDirect | [Four GPU-buffer passes](research/r5-janus-live.md#gpu-buffer-validation): peer memory and DMA-BUF in both directions | Tested paths passed; both pool-wide assessments remain **unknown**. Physical ACS is hidden. |
| 🟡 Fabric and ownership | [128 directed paths passed](research/r1-multus.md) in a separate test | Confirm all-to-all reachability and explicit RDMA units. Site operators coordinate unrelated NIC users. |

The shared Janus class is **approved and published**. The administrator
confirmed the form factor and allocation policy. Other NIC consumers remain
a site responsibility. Publication does not authorize a serving workload.

### Shared inventory and admin edits

```mermaid
flowchart TD
    Helm["🟢 Helm install: create missing documents only"] --> Private
    Helm --> Draft["iha-staged"]
    Draft --> Review
    Helm --> Job["🟢 Suspended template: manual refresh passed"]
    Job -->|Manual Job| Fresh
    Admin["Administrator edits"] --> Draft
    Review["shared review: compare draft and applied settings"]
    Live["Node, provider and NAD reads"] --> Review
    Private["iha-inventory: snapshots and last applied bindings"] --> Review
    Review --> Apply{"Same digest, no blockers and any DRA switch confirmed?"}
    Apply -->|No| Hold["Reject and request fresh review"]
    Apply -->|Yes| Private
    Fresh["shared refresh: live reads and optional new snapshots"] --> Check["Recheck applied settings only"]
    Private --> Check
    Check -->|Network drift only| GPU["Retain separately approved GPU path"]
    GPU --> Publish
    Check -->|GPU drift or no independent approval| Withhold["Keep settings, withdraw affected entries"]
    Check -->|Still approved| Publish["iha-catalog: approved names and selectors"]
    Apply -->|Approved| Publish
    Withhold --> Publish
    Publish --> Consumer["Restricted consumer read"]
```

Helm upgrades and rollbacks manage the installation, not the three live
documents. Refresh never writes the draft or applies edits. [Manual remapping](shared-inventory.md#tracked-follow-up-hardware-replacement)
is required after a class identity change. Live whole-node shared RoCE
publication survived an on-cluster refresh without changing the draft.

## 3. Compatibility and adaptation

**Decision:** for the selected model, suggest recipes that fit
[approved hardware capabilities and placement](hardware-inventory-contract.md#placement-boundary),
independent of current GPU use. Defer SLO-based filtering and ranking until
the catalog has enough comparable recipes. Hardware fit alone does not
establish that a recipe meets a latency or throughput target.
[Exported snapshots](shared-inventory.md#export-capabilities-for-offline-matching)
support offline matching in Alpha 5. All 19 Janus entry results
matched live screening, including placement pins. Rendering revalidates
live. The local ConfigIQ Recipes integration uses this split. See the
[handoff](research/README.md#current-handoff).

```mermaid
flowchart TB
    Recipe["Pinned recipe and hardware requirements"] --> Checks
    Site["Trusted static binding or live-reviewed candidate"] --> Checks
    Shared["Applied administrator bindings"] --> Resolve{"Exactly one approved strategy<br/>for this class, project and role?"}
    Resolve -->|Yes| Checks
    Resolve -->|No| Block
    Checks["Evaluate all applicable checks"] --> GPU["Model, variant, dedicated GPUs,<br/>interconnect and domain layout"]
    Checks --> Placement["Approved selector AND recipe AND caller rules per role"]
    Placement --> Terms["Required node affinity: OR of AND terms<br/>Count each matching node once"]
    Terms --> Capacity["Check narrowed CPU and memory floors<br/>and distinct PP2 nodes"]
    Terms --> Pin["Pin effective rules and membership per role"]
    Pin --> Decision
    Checks --> Network["Distributed: transport, port count,<br/>rates, resources and fabric"]
    Network --> Whole["Shared host-device: all GPUs and approved NADs"]
    Network --> Pair["Composite (lab): one pair per GPU<br/>Driver prepares GPU and NIC"]
    Pair --> Decision
    Whole --> Advisory["Other NIC consumers: site coordination advisory"]
    Advisory --> Decision
    Network --> Direct["Check GPUDirect if required"]
    Network -.-> Partial["🔵 Partial-node prefill or decode"]
    Partial -.-> VF["🔵 SR-IOV: one VF per participating port per pod"]
    Partial -.-> DRA["🔵 Lab composite resource<br/>composite.dra.io/gpu-nic-pair"]
    GPU --> Decision["Keep all reasons and apply precedence"]
    Capacity --> Decision
    Direct --> Decision
    Decision -->|Unsupported, incompatible or indeterminate| Block["Withhold manifest"]
    Decision -->|Compatible, with or without warnings| Adapt["Bind site resources, selectors and strategy-specific attachments"]
    Adapt --> Output["Preserve recipe settings; return YAML, digest and diff"]
```

Strongest decision wins: `unsupported` → `incompatible` → `indeterminate` →
`compatible_with_warnings` → `compatible`. A slower comparable port can warn;
extra bandwidth cannot replace missing ports. A split 4+4 NVLink layout
does not satisfy an unqualified TP8 requirement. See the [hardware contract](hardware-inventory-contract.md)
and [offline examples](offline-cli.md).

[Strategy selection is administrator-defined](hardware-inventory-contract.md#administrator-defined-strategy-selection).
Automatic ranking and fallback are deferred. For [partial-node prefill and decode](hardware-inventory-contract.md#partial-node-prefill-and-decode),
the first round targets per-port SR-IOV or the existing composite pair
resource. Independent GPU and NIC DRA configuration is deferred. Whole-node
shared RDMA is not a fallback. Current P/D layouts remain unsupported.

## 4. Playbooks and ConfigIQ

```mermaid
flowchart TB
    subgraph Plugin["ConfigIQ plugin · agreed integration"]
        Snapshot["🟢 Alpha 5 snapshot + Playbooks catalog"] --> Recipes["🟡 Native Recipes page"]
        Recipes --> Choice{"Suitable recipe and user intent?"}
        Choice -->|Customize| Intent["🟡 Pass checkpoint to sizing"]
        Intent --> SLO["🟡 ConfigIQ: collect SLOs and optimize"]
    end
    Choice -->|Quick Deploy| PB["🟢 Playbooks: preserve tested recipe"]
    Ref["🔵 AISimulate SDK reference data"] -.-> SLO
    Pool["🟡 Approved hardware inventory<br/>Local or staged ConfigMaps"] -.-> SLO
    Pool --> Adapter["🟢 Shared adapter: check and bind"]
    PB --> Adapter
    SLO -.-> Adapter
    Adapter --> Preview["🟡 Review manifest and changes"]
    Preview --> Dashboard["🟡 Caller dry run, confirmation and create"]
    Dashboard -.-> Runtime["⚪ RHOAI manages service"]
```

The [Recipes integration](first-stage.md#11-recipes-in-configiq) follows
Yuchen’s v1.4 experience inside ConfigIQ. The standalone preview is a
development aid. Playbooks owns tested settings. ConfigIQ owns optimization, including future
evaluation of independent TP4 replicas on split hardware. The adapter checks
the selected configuration; it does not merge arguments from both sources.
See [API design](research/r8-api-contracts.md) and [profile design](research/r9-hierarchical-playbooks-profiles.md).

## 5. Roadmap

```mermaid
flowchart TD
    Now["🟢 Packaged discovery on Janus"] --> Paths["🟢 Offline GPU–NIC locality"]
    Paths --> Evidence["🟢 Scoped GPUDirect evidence on Janus"]
    Paths -.-> Metal["🔵 Deferred until access<br/>Bare-metal paths and ACS"]
    Metal -.-> Qualification["🔵 Physical qualification"]
    Evidence --> Classes["🟢 Recipe-independent class discovery"]
    Classes --> Review["🟢 Local class approval and revocation"]
    Review --> Match["🟢 Catalog-wide hardware screening"]
    Match --> Shared["🟢 Janus class published and refreshed"]
    Shared --> Access["🟢 Editor, reviewer, consumer and refresh RBAC checks"]
    Shared --> Resolver["🟢 Alpha 4 resolver on Janus: shared RoCE"]
    Resolver --> Composite["🟡 Composite rendering verified in memory"]
    Composite --> Prepare["🟢 Live admission and preparation: 1, 2 and 8 pairs"]
    Prepare --> Scale["🟡 Concurrent claims verified; isolation and multi-node open"]
    Resolver --> Export["🟢 Local snapshot export and offline matching"]
    Export --> Consumers["🟡 Local ConfigIQ Recipes and sizing handoff"]
    Shared --> Chart["🟢 Helm lifecycle and consumer RBAC on Janus"]
    Registry["🟢 GHCR image: anonymous pull verified"] --> Chart
    Chart --> Install["🟢 Clean installation and CPU-only refresh"]
    Install --> Repeat["🔵 Second-operator rehearsal"]
```

This is the recommended work order. The table tracks work across repositories,
independently of the [original design phases](distributed-inference-inventory.md).

| Workstream | Status | Next evidence or deliverable |
|---|---|---|
| Phase 0 inference | 🟢 Janus passed | Retain the [reference manifest and diff](../fixtures/kimi-k3/rhoai-3.6/README.md). |
| Core adapter | 🟢 Python, CLI, local API, compatibility and rendering | Extend [fixture coverage](../fixtures/glm-5.3-flash/rhoai-3.6/README.md) as new hardware is qualified. |
| RHAII collector | 🟢 [Fork build d25cead](publishing.md#passive-collector) on both Janus VMs using a restricted launcher | Bare-metal comparison awaits owner access. |
| GPUDirect and active tests | 🟢 [Scoped transfer import](discovery.md#gpu-buffer-validation) verified on Janus | Keep partial evidence scoped; define required paths for future hardware classes. |
| Fabric and allocation | 🟡 Whole-node shared RoCE validated; [four concurrent two-pair allocations](research/janus-composite.md#concurrent-allocation) verified at claim level | In-pod isolation, independent reuse, multi-node preparation and per-port SR-IOV remain open. |
| Hardware classes and approvals | 🟢 [Local hardware approval](classes.md#local-hardware-approval), separate from recipe-binding approval | Keep local decisions separate from shared publication. |
| P0 placement | 🟢 [Selector and required label affinity intersection](shared-inventory.md#narrow-placement) checked read-only against Janus from the working tree | Carry the placement pin into dashboard review. Preferred affinity, field matching, pod affinity and P/D stay deferred. |
| Infrastructure context | 🟢 [Provider-qualified SKU](research/janus-helm.md#alpha-3-infrastructure-metadata) published on Janus and verified after refresh | Keep provider-specific reference mappings separate from placement. |
| Shared inventory | 🟢 [Janus project review](research/janus-helm.md#project-specific-binding-review) verified the applied shared RoCE mapping through CLI and HTTP | Qualify additional administrator-selected strategies. |
| Catalog matching | 🟢 [Reviewer and operator agree](research/janus-helm.md#alpha-2-publication): 19 entries, three 3.6 suggestions plus one older 3.5 suggestion with a warning | [Cross-version RHOAI manifest adaptation is deferred](research/README.md#deferred-items) pending qualification of each version pair, starting with 3.5 → 3.6. |
| Administrator UI | 🟡 [Read-only class API](classes.md#class-review-api) displays current decisions and blockers | Future UI decisions should call the same Python services as the CLI. |
| Playbooks | 🟡 Local preview consumes adapter output | Complete [reference network metadata](https://github.com/openshift-psap/inference-playbooks/issues/298) and supply recipe content to ConfigIQ. |
| ConfigIQ | 🟡 Native [Recipes](first-stage.md#11-recipes-in-configiq) tested locally; [design PR](https://github.com/redhat-performance/configiq/pull/396) is separate | Verify dashboard service proxy access and restricted caller deployment. Connect custom sizing outputs to approved mappings separately. |
| Installation | 🟢 [Janus Helm install](research/janus-helm.md#clean-administrator-install) and manual refresh passed | Repeat the [runbook](first-stage.md#12-janus-installation-rehearsal) with a second operator. |
| Distribution | 🟢 [Public repository and verified GHCR image](publishing.md) | Janus refresh used the pinned image from `c2af867`. |
| Dashboard | 🟡 Local browser test with simulated dry run and create | Demonstrate live caller-authorized submission and lifecycle handoff. |
| Upstream adoption | 🔵 [RHAII contribution plan](research/rhaii-upstream-plan.md) | Prepare locally; explicit approval per PR before pushing. Track [adapter transfer review](transfer-review.md) separately. |

### Keeping this map current

Update this map and the [working notes](research/README.md#current-handoff)
in the same change. Keep review dates, status, next steps and deferrals aligned.
Show changed flows and milestones here; record evidence, limitations and
handoff details in the notes. Keep raw identifiers in private snapshots.
