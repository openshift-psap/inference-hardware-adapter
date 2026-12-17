# Hardware inventory contract · proposed v1alpha1

This design defines the proposed wire format for the [shared adapter](distributed-inference-inventory.md). The existing [JSON Schema](hardware-inventory-v1alpha1.schema.json) covers `NodeTypeCatalog` and `HardwareInventory`. The companion `DeploymentProfile` below is a design sketch only. Phase 0 supplies the catalog and profile statically. The later RHAII publisher produces the private inventory. These are proposed documents, not installed Kubernetes CRDs.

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

### Deployment profile · adapter only

The catalog remains minimal. The cluster-side adapter resolves `spec.nodeType` against exactly one catalog entry by name. Use its selector directly, never duplicate it in the profile. Pin the profile revision for review. A class summarizes homogeneous hardware; node count indicates structural fit, not availability. The site must explicitly approve a matching resource and attachment recipe. This example is a **static test fixture** for the [Kimi-K3 handoff](phase-0-multi-node-manifests.md), not a live allocation or measured capability.

```json
{
  "apiVersion": "inventory.rhaii.io/v1alpha1",
  "kind": "DeploymentProfile",
  "metadata": {"name": "janus-kimi-reference", "revision": "fixture-1"},
  "spec": {
    "nodeType": "h200-8-roce-a",
    "hardware": {
      "accelerator": "NVIDIA-H200",
      "acceleratorsPerNode": 8,
      "nodeCount": 2,
      "nvlink": "full"
    },
    "network": {"transport": "roce", "connectivity": "all-to-all"},
    "bindings": [
      {"role": "leader", "mode": "composite", "resources": {"composite.dra.io/gpu-nic-pair": 8}},
      {"role": "worker", "mode": "composite", "resources": {"composite.dra.io/gpu-nic-pair": 8}}
    ]
  }
}
```

`bindings` describes per-pod accelerator and network allocation, not CPU or memory overrides. Use one binding per required role. `resources` maps extended resource names to positive integer units; `claimTemplates` and `attachments` are approved project-local references. `shared`, `sriov`, `dra`, `composite` and `device-plugin` describe allocation semantics, not hardware models. Resolve references, check each role and reject duplicate writers, including admission injection. A DRA claim may own GPU, NIC or both. Never double request a device. Only declared and supported mappings may render; schema validity alone cannot assert equivalence. For a non-networked recipe omit `network`; distributed RDMA requires a matching group and transport. Keep credentials out of these documents.

The adapter returns compatible class IDs or a specific mismatch/unknown reason. Match the exact Playbooks hardware requirements or evaluated ConfigIQ system against trusted catalog mappings, not slug text. If a site requests different performance settings, carry the pinned Playbooks reference and explicit user changes into sizing instead of modifying the original recipe.

## 2. GPUDirect RDMA support matrix

| Registration | Stack evidence | Decision |
|---|---|---|
| `dma-buf` | MOFED confirmed | Eligible for passive assessment or administrator declaration. MOFED alone is not proof of GPUDirect operation. |
| `dma-buf` | No MOFED, including inbox-only | Unsupported regardless of administrator capability override. |
| `dma-buf` | MOFED unknown | Withhold eligibility until the stack is confirmed. |
| `peermem` | Compatible OFED and `nvidia_peermem` | Evaluate independently of DMA-BUF. |
| Unknown registration | Any | Do not advertise a GPUDirect-required class. |

An administrator may supply `gpudirectRDMA: true` for an otherwise supported configuration. Preserve `declared` separately from `expected` (passive) and `validated` (successful active GPU-buffer transfer). Explicit failures take precedence. Match the installed stack, not just operator intent.

## 3. Mandatory fabric invariant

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

Only the first two identifiers and `eligible=true` are required in the generated selector. The publisher must evaluate all other conditions first. Eligibility requires matching hardware, homogeneous transport, all-to-all connectivity and the capabilities required by that class. A multi-node request needs at least two distinct eligible nodes. A node type alone is not a fabric boundary.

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

Illustrative single record, not a complete distributed deployment. Group names and node UIDs must be unique. Resolve each `fabricGroup` against `groups[].name`; derive the transport and connectivity labels from that group. Reject conflicting records or an eligible node in a failed/unknown group. These cross-record checks belong to the publisher. Replace old membership on rerun. Rerun after cluster changes; no background refresh or TTL.

Keep `apiVersion`, `kind`, names, field types and semantics stable. Omitted optional evidence means unavailable, not false or zero. Readers ignore unknown optional fields, reject unknown major/schema versions and never infer eligibility from unfamiliar states. Add optional fields compatibly; use a new version for required fields, changed meanings or incompatible enum changes. Keep provider-specific observations out of the ConfigIQ contract.
