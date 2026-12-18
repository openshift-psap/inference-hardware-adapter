# R9 · Keep Playbooks hardware profiles flat

**Decision: keep one concrete, independently revisioned file per distinct reference configuration.** Reuse the same file across recipes. Do not introduce parents, fragments, host overlays or a “most specific profile” search. A larger CPU or memory allocation alone does not justify another profile.

## Proposed minimum for new or revised Playbooks profiles

These are adapter design decisions for upstream discussion, not changes to the pinned v1 schema. Keep existing metadata and provenance rules.

| Field | When required | Interpretation |
|---|---|---|
| `accelerators.vendor`, `model`, `count_per_node` | Always | Existing identity and physical GPU count. |
| `accelerators.form_factor` | Always | Match exact form factor. H200 SXM and H200 NVL are not interchangeable. |
| `accelerators.intra_node_interconnect` | Always | Declare the actual interconnect, including PCIe where applicable. A single GPU may explicitly state no peer interconnect. Missing evidence is not `none`. |
| `network.inter_node_transport`, `network.rdma` | Multi-node recipe | Identify fabric and RDMA requirement. For RoCE and InfiniBand require `rdma: true`. |
| `network.ports_per_node` | Multi-node recipe | Exact count of distinct data ports participating per node. Exclude management and unused interfaces. |
| `network.link_speed_gbps` | Multi-node recipe | Positive decimal Gb/s **per participating port**, never aggregate throughput. One scalar assumes uniform reference ports. |

The profile validator checks field values; the recipe validator knows whether the selected layout needs multiple nodes and must require a complete network block on its referenced profile. Do not infer this from cluster size or the mere possibility of spreading independent replicas. A single-node recipe may still declare network requirements explicitly.

Only dedicated full GPUs are eligible. MIG instances, time-sliced replicas and MPS shares are unsupported. Do not require a `sharing` field from authors. Check actual device mode separately. CPU and host memory requests come directly from each role of the selected recipe after platform overrides.

## Findings at the pinned revision

Source: [openshift-psap/inference-playbooks `main`, 2026-12-17][tree], `677ce00d885a91274141c282f105746bf07acbb3`. The local reference at `1ddabea` was stale. Three Muse Spark Open probes covered profile/recipe overlap, consumers and provenance, and synthetic offline resolution. The [inventory contract](../hardware-inventory-contract.md), [R7](r7-hardware-classification.md) and [R8](r8-api-contracts.md) describe adapter design, not upstream schema rules.

### What a valid profile guarantees

The [v1 schema][schema] requires `schema_version`, `profile_id`, `profile_revision`, `kind`, `accelerator_key`, `accelerators` and `correction_log`. Inside `accelerators`, **only `vendor`, `model` and `count_per_node` are required**. Form factor, GPU memory and interconnect are optional. `host` is an optional object without typed members. `network` is optional with no required members. Existing files use `network.required`, but the schema does not define that property. Schema validity does not certify deployment readiness.

### How much is actually shared?

Counted [profile files][profiles] and direct `models/*/recipes/*/recipe.yaml` references. Of 20 files named `recipe.yaml`, four are historical `results/*/configuration-evidence/` copies. The 16 primary recipes reference six of eight profiles.

| Flat reference | Primary recipes | Relevant differences |
|---|---:|---|
| H200 SXM ×8 NVLink | 6 | x86_64, 512 GiB minimum, network not required |
| H200 SXM ×8 NVLink RoCE | 1 | Same host floor, RoCE RDMA required; Kimi-K3 |
| CoreWeave H200 ×8 | 1 | x86_64, CPU count 128, 2014 GiB recorded, network not required |
| IBM Cloud H200 ×8 | 3 | CPU count 160, 1792 GiB recorded, architecture omitted, RoCE RDMA, bandwidth value 400 |
| OCI GB200 ×4 rack 1 / rack 3 | 0 / 4 | Separate references; network notes without a transport guarantee |
| B200 ×8 / MI355X ×8 | 1 / 0 | Host and network omitted |

The file rows resolve inconsistent probe summaries: **four** H200 profiles, **six** eight-GPU profiles across all models, **five** profiles with GPU memory, **four** with host memory and **three** with architecture. Two declare RoCE and `rdma: true`; six omit `rdma`, including two with `required: false`. No profile specifies a structured physical NIC or participating port count. The resource-request buckets in the overlap probe double-counted a recipe; the totals above use direct bindings, not request buckets.

Thus `amd64 + 8 GPUs + 8 NICs + RDMA` is not an evidenced common base. The closest pair shares accelerator and host fields but differs precisely where network obligations change. Sharing a file across six recipes already avoids six copies. The remaining duplication buys independent attribution.

### What consumers rely on

- [Validation][validate] and [profile evidence checks][evidence] use a concrete path, filename-stem ID, derived accelerator key, increasing integer revision and corresponding correction entry. Changing accelerator vendor/model/count requires a new file. Do not delete or rename historical profiles.
- [Recipes][recipe-schema] refer to one path. [Rendering][render] uses accelerator vendor for GPU resource selection; platform overrides and final manifest overlays belong to the recipe. A network note does not inject a site binding. Profile pointers and manifest drift checks need the same concrete input.
- The [catalog][catalog] exposes profile data, path, revision and source to the [site][site]. Its configuration signature includes the canonical profile SHA-256 alongside workload and runtime details. [Benchmark runs][run] record profile path and integer revision. Matching a GPU filter or accelerator key does not establish evidence equivalence.

Keep the original source commit, profile body, run attribution and final artifacts for replay. A correction, even optional metadata added to a profile, changes its digest and requires normal revision/log handling. Do not backfill old runs from HEAD, rewrite architecture spellings in hashed inputs, transfer badges across profiles or weaken full-signature checks to hash-only equality. Adding an optional schema property alone need not rewrite any profile.

## Why hierarchy fails the cost test

| Option | Matching and explanation | Maintenance and evidence |
|---|---|---|
| **Separate flat files** | Follow the selected recipe's path. Explain one reference against each site class. | Some repeated YAML; corrections affect explicit files and their consumers. |
| Authoring-time single inheritance, flattened before matching | Same matcher only if fully materialized leaves are the sole public inputs. Still no answer to overlapping minima. | Generator, allowed override list, deterministic output, parent pins, cycle/missing-parent errors, regeneration and drift checks. Review every affected leaf revision and log. |
| Runtime composition | Consumers must agree which fragments apply, who wins and which field came from where. Partial evidence makes automatic selection harder. | Dependency graph, conflict checks, versioned resolver, input pins and replay across validation, render, catalog and evidence. |

The offline experiment demonstrated failure modes, not a migration plan. A naive child changed H200 to B200 silently. RoCE → InfiniBand retained an unrelated bandwidth value. A blank parent bypassed lookup; missing parents and cycles needed explicit checks. Overlapping host fragments gave order-dependent results under last-wins. Sorting JSON keys made an already resolved object deterministic, but a parent change from 400 to 200 changed a child's hash without changing its revision. The synthetic “eight NIC” base itself contained no port count. A successful merge proves neither hardware facts nor compatibility.

**Go/no-go:** reject any scheme requiring hierarchy-aware matching, implicit precedence or weaker replay. Even authoring-only generation would need repeated, measured correction work large enough to pay for those extra checks. The current inventory does not show that benefit.

## Recommended interpretation and smallest possible extension

### Keep the responsibilities separate

| Owner | Responsibility |
|---|---|
| Playbooks profile | Portable reference identity, documented capabilities and explicitly stated minima. Leave unavailable facts absent. Use separate flat files when materially different reference configurations must coexist. |
| Recipe and selected platform artifact | Actual role layout, replicas, requests, precision, runtime, flags and source allocation. A per-pod request is not a node specification. |
| Adapter | Compare trusted requirements with observed classes, then check joint recipe fit. Preserve evidence scope and explain differences. Do not infer requirements from names, notes or resource counts. |
| Site administrator | Approve class membership, fabric reachability, allocation units, resource keys, per-role port mappings and attachments. A local substitution cannot edit the benchmark reference or relax a hard requirement. |

Compare `amd64` with `x86_64` and `arm64` with `aarch64` through a documented comparison-only alias map. Preserve raw values; absent or unrecognized architecture cannot prove equality. Treat `cpu_count` and `memory_gib` as recorded values unless their basis is defined. Physical cores, logical CPUs and Kubernetes CPU requests are not interchangeable. Compare explicit host floors such as `memory_min_gib` inclusively on the stated basis; compare effective pod requests against allocatable millicores and bytes separately (1 GiB = 2³⁰ bytes). Never sum across nodes to satisfy one pod. A nominal GPU descriptor is not automatically a per-device minimum: [R7's 141 GiB example](r7-hardware-classification.md#kimi-k3-distinguish-source-observation-and-assumption) shows why interpretation matters.

### Would one port field suffice?

**For count, yes; for per-link speed, no.** Count distinct participating data ports per node in the reference layout, excluding management and unused ports. Extra installed ports need not participate. If a legacy source reports only inventory totals or a minimum, flag missing reference evidence rather than treating that value as the participating count.

```yaml
# Illustrative homogeneous reference, not recovered Kimi-K3 metadata.
network:
  inter_node_transport: roce
  rdma: true
  ports_per_node: 8
  link_speed_gbps: 200
```

Four dual-port cards can supply eight ports. Eight VFs on one port cannot. Eight GPU/NIC pair allocations, eight logical attachment slots, eight NADs or one shared RDMA unit do not independently establish eight distinct physical ports. Require a trusted mapping; a guest view may not expose physical ancestry. Count neither aliases nor overlapping provider advertisements twice.

The schema constrains `inter_node_bandwidth_gbe` to a positive number. It does **not** define per-port versus aggregate scope, nominal versus negotiated rate, or a minimum. [IBM Cloud's `400`][ibm] cannot be multiplied or divided by a port count, applied to Kimi, or compared blindly with a measured link. Eight 200 Gb/s ports and four 400 Gb/s ports have the same arithmetic sum but different layouts; neither sum proves throughput.

Keep the legacy value as supplied. Use a distinct `link_speed_gbps` field for the required reference rate. Do not silently recast legacy values or average unlike ports. A slower comparable target link warns and offers ConfigIQ; it does not disqualify a functional match. A missing reference speed means an incomplete multi-node profile, not a speed warning.

`required: false` does not establish absent hardware. A trusted no-RDMA requirement needs no RDMA proof; TCP can still require networking. Missing network data does not mean `none`. RoCE and InfiniBand are distinct; `rdma: true` alone does not choose one. Flag contradictions rather than accepting the experiment's overly broad rule that `rdma: false` implies no network.

## Deployment-time checks and examples

Start from the selected recipe and pinned profile. Compare each approved class against explicit hardware requirements, then check roles together on distinct eligible nodes, including placement, allocatable resources, fabric and approved bindings. Return all eligible classes; require explicit selection for deployment when more than one fits. Neither file order, provider detail nor number of populated fields wins. A 1 TiB host satisfies both 512 GiB and 1024 GiB floors; neither floor identifies the tested profile.

**Kimi-K3:** the [recipe][kimi] selects [H200 RoCE revision 3][roce] despite `-r1` in the filename. Its [RHOAI artifact][manifest] has TP8 × PP2, one leader and one worker on distinct nodes, each requesting 32 CPUs, 512 GiB and eight composite pairs. The reference records x86_64, eight H200 SXM GPUs, NVLink, a 512 GiB host floor and RoCE RDMA. CPU count, NIC topology and link speed remain unknown. The [Janus substitution](phase-0-janus.md) with one shared unit and eight attachments per pod is site evidence, not a portable default. No Kimi 400→200 warning is justified. A class can match the GPU shape yet lack proof of the required binding.

Suggested acceptance cases for the [adapter decision model](../hardware-inventory-contract.md#compatibility-results), not additional Playbooks schema requirements:

| Case | Expected result |
|---|---|
| Legacy B200 profile missing form factor | Remains readable for historical evidence. Obtain missing identity facts for the new profile contract. |
| 512 GiB installed, 500 GiB allocatable, pod requests 512 GiB | Host floor can pass; recipe `incompatible` on that node. |
| Eight participating ports required; four proven available vs eight VFs of unknown ancestry | First `incompatible`; second `indeterminate`, not a count match. |
| 8 × 200 Gbps required; 4 × 400 Gbps offered | Block Quick Deploy with `port_layout`. Equal aggregate bandwidth does not permit a different port count. Alternative layouts are deferred. |
| Required RoCE, only IB available vs missing role NAD mapping | Transport `incompatible` vs `indeterminate` / `missing_binding`. |
| No RDMA obligation, unknown RDMA capability | Skip that check. Evaluate remaining requirements normally. |
| Multi-node recipe missing port count or per-port speed | Flag an incomplete reference; never backfill from the target site. Unchanged historical artifacts retain their hashes. |

Report the evaluated revision, class, role, field, expected and observed values, reason and severity. Distinguish a known mismatch from missing or conflicting evidence and an unsupported binding. Withhold deployment on blockers. Structural fit is neither a capacity reservation nor a benchmark result.

## Migration and deferred work

Keep historical v1 records readable. Obtain missing values from the reference environment and publish a reviewed profile revision with a correction log. The manually validated Janus binding does not retroactively fill the Kimi reference. Agree with maintainers on the schema rollout, how to represent mixed-speed reference ports.

**Later: MTU and GID verification.** On the actual workload interface, distinguish netdevice MTU from active RDMA port MTU and end-to-end path MTU. Correlate each HCA, port, GID index, type, address family and IP with the attached pod netdevice after CNI setup. Compare with runtime selection. A VF or different driver can change the index; never default every deployment to Janus's index 3. Track performance impact separately. Neither MTU nor GID index is a required portable profile field.

[tree]: https://github.com/openshift-psap/inference-playbooks/tree/677ce00d885a91274141c282f105746bf07acbb3
[profiles]: https://github.com/openshift-psap/inference-playbooks/tree/677ce00d885a91274141c282f105746bf07acbb3/hardware-profiles
[schema]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/schema/hardware-profile.schema.json
[validate]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/tools/validate.py
[evidence]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/tools/recipe_evidence.py
[recipe-schema]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/schema/recipe.schema.json
[render]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/tools/render.py
[catalog]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/tools/catalog.py
[site]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/site/app.js
[run]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/schema/benchmark-run.schema.json
[ibm]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/hardware-profiles/ibmcloud-h200-gx3d-160x1792x8h200.yaml
[roce]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/hardware-profiles/nvidia-h200-sxm-8x-nvlink-roce-r1.yaml
[kimi]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/recipe.yaml
[manifest]: https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml
