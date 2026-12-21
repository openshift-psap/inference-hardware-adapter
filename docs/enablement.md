# What to record before publishing a hardware class

Start with GPU facts. Add networking details when a workload needs them.
The hardware profile can grow without changing how GPU-only pods request
devices. A networked pod may need a different allocation altogether.
Neither DRA path requires first approving a shared Multus binding.

These stages describe what the administrator knows and approves. They
aren't Kubernetes labels or a `stage` field. IHA reads existing labels,
checks them against device evidence and publishes a selector. Giving a
class a name like `h200-roce` doesn't enable RDMA.

## 1. GPUs only

**Discover.** Run `adapter classes discover` and inspect `hardware`,
`allocations`, `selector` and `approvalBlockers`. Check the GPU product
and count labels (`nvidia.com/gpu.product`, `nvidia.com/gpu.count`),
instance type where present, and the dedicated GPU resource advertised
by the device plugin. The selector must identify just this class.

**Verify.** Labels are enough to start discovery, but they don't prove
peer connectivity. Supply [node snapshots](discovery.md#optional-passive-rhaii-snapshots)
for topology evidence. Check GPU memory and NVLink domains: two groups of
four GPUs don't establish an eight-GPU domain. Confirm the form factor
independently. Use dedicated whole GPUs, not MIG, time slicing or MPS.

**Record.** In the [shared binding](shared-inventory.md#operator-workflow),
start with this entry under `bindings`. Replace the placeholder with the
reviewed class ID. No project, fabric or network field is needed.

```yaml
- name: h200-8
  classId: "sha256:<full digest from shared review>"
  formFactor: SXM
```

Stop here if pods only request GPUs. Kubernetes can allocate fewer GPUs
than a node contains, but the current recipe renderer requires an exact
per-node GPU count. Two eight-GPU workers can't satisfy one pod asking
for sixteen GPUs.

## 2. Whole-node RDMA

Use this path when one pod consumes **all dedicated GPUs on its worker**
and needs access to every participating data port. It does not guarantee
a particular GPU–NIC pairing for a pod using part of the node.

**Identify the fabric first.** Record the link layer, participating ports
per node, per-port speed and which nodes and ports can reach each other.
Exclude management ports. Check that each participating port can reach
every participating port on the other workers in both directions. A port
being active doesn't prove connectivity or GPUDirect RDMA.

| Fabric | What to check | What IHA can publish today |
|---|---|---|
| RoCE (RDMA over Converged Ethernet) | Shared RDMA resource and units per pod, project-local Multus NetworkAttachmentDefinitions (NADs), and which physical port each attachment exposes | `sharedRoce` for a verified whole-node mapping |
| Native InfiniBand (IB) | Active IB ports, fabric membership, partition access and how the workload gets all required devices | Discovery can report IB ports. There is no shared IB binding yet. Keep the GPU-only entry and retain IB evidence privately. |

**Record for RoCE.** Add this block alongside `formFactor` on the same
entry. This example assumes one shared resource unit grants access to both
ports. Verify that with the site operator; the number of units is independent
of the number of NADs. NAD order determines interface order.

```yaml
sharedRoce:
  project: inference
  fabricGroup: fabric-a
  resource: nvidia.com/roce
  unitsPerPod: 1
  nads:
    - rail-a
    - rail-b
  allToAll: true
```

Only set `allToAll: true` after confirming reachability. Whole-node GPU
allocation doesn't exclude unrelated NIC users. Unless the site guarantees
exclusive access, leave `exclusivePorts` unset and coordinate other users.
See [shared RDMA and SR-IOV](hardware-inventory-contract.md#shared-rdma-versus-sr-iov)
for the distinction between shared units and dedicated virtual functions.

## 3. Dynamic Resource Allocation (DRA)

### 3a. Native ResourceClaimTemplates (proposed)

A GPU-only workload can use a GPU-only template. When GPU and NIC placement
must be coordinated, approve a **single template with both requests** for
that workload. Don't append a NIC claim to the GPU-only template or add
the claim on top of device-plugin GPU requests. Keep the GPU-only path for
workloads that still use it.

For example, one GPU and one NIC must share a PCI root. Use CEL selectors
on each request to filter individual devices. Then constrain the two named
requests together under `spec.spec.devices` in the template:

```yaml
constraints:
  - requests: [gpu-0, nic-0]
    matchAttribute: topology.example.com/pciRoot
```

The attribute is illustrative. Both drivers must expose the same qualified
attribute with compatible types and meaningful values. CEL selectors cannot
compare a GPU with another request's NIC. A single equality constraint over
eight GPUs and eight NICs would require **all sixteen** to share one value.
For pairwise locality use separate named requests and a constraint per
pair. That alone doesn't require different pairs to use different roots.
If the drivers cannot express the required relationship, report the gap.
See the Kubernetes [ResourceClaim API](https://kubernetes.io/docs/reference/kubernetes-api/workload-resources/resource-claim-v1/).

Review the project, role, device classes, counts, selectors and constraints
as one allocation. Pin the template contents, not just its name. A change
to either request requires reviewing the combined allocation again. IHA
does not yet publish or render these native templates.

### 3b. Driver-managed composite pairs (lab use, implemented for RoCE)

We use composite DRA extensively for testing and demos. A workload asks for
a number of pairs, and the driver handles GPU and NIC selection and
preparation. This keeps the workload manifest simple. **Neither RHOAI nor
OpenShift provides product support for this allocation path.** IHA can
adapt a source manifest that uses pairs to an approved whole-node shared
RoCE mapping without requiring the composite driver on the target cluster.

Use this path when the installed driver exposes
`composite.dra.io/gpu-nic-pair`. DRA support alone isn't enough.
Check the advertised pairs against the GPU and active Ethernet NIC
endpoints in the snapshots. Confirm that the project can use the driver
and that it prepares the devices. An advertised pair isn't proof that
preparation succeeded.

**Record.** Keep the stage 1 fields and use `compositeRoce` **instead of**
`sharedRoce`. Confirm fabric reachability as in stage 2.

```yaml
compositeRoce:
  project: inference
  fabricGroup: fabric-a
  allToAll: true
```

For the current distributed eight-GPU example, each pod requests and limits
the composite resource to eight. Publication requires at least two nodes
with a verified pair for each GPU. Smaller single-worker driver tests do
not establish partial-node recipe support. Don't add separate GPU or
NIC requests, explicit claims or Multus annotations. Independent GPU and
NIC claims aren't supported by this binding. See the
[rendered example and validation limits](shared-inventory.md#driver-managed-composite-roce).

## Approval policy

**Adding network information preserves existing GPU approvals. Moving to
DRA requires planned reapproval of affected bindings.** See the
[upgrade procedure](shared-inventory.md#upgrading-from-alpha-5) before
changing network providers on an Alpha 5 installation.

Keep a stable pool identity and approve each use separately. For each
approval record the eligible members, hardware facts and allocation policy
it relies on. Recheck those dependencies on refresh. For example:

| Change | What needs review |
|---|---|
| Add port, fabric, shared RDMA or Multus/NAD information | Keep existing GPU approvals. Review only the new network mapping before making it available. Incomplete network information blocks that mapping alone. |
| Discover a DRA offer | Report it for review. Discovery does not switch the allocator or authorize a migration. |
| Move an existing pool to native or composite DRA | Plan a cutover and explicitly reapprove all affected bindings, including GPU-only bindings whose allocation changes. |
| A NAD changes | Recheck the shared mapping that references it. A native claim that doesn't depend on that NAD is unaffected. |
| A NIC selector changes inside a combined template | Review the entire GPU–NIC template, not the independent GPU-only allocation. |
| A GPU disappears, the eligible pool changes or allocators contend for the same devices | Withhold affected approvals until their dependencies are verified again. |

Approval of GPU facts and network facts separately does **not** approve
their combination. Require one administrator-selected mapping for each
applicable project, role and workload requirement. Never add overlapping
capacities, silently switch strategies or infer allocator coordination.

### Plan the DRA cutover

1. Identify affected pools, projects and roles. Record the current bindings
   and a rollback plan. Check which GPU-only workloads still need a device
   plugin and how both allocators will avoid assigning the same devices.
2. Validate the replacement allocation on the target workers. Review native
   templates as a unit, including GPU and NIC constraints, or verify the
   composite driver's pairing and preparation. Check which workloads would
   gain or lose compatibility.
3. Reapprove affected bindings against the new evidence before enabling
   them. Regenerate exports and repeat matching and rendering. If validation
   fails, withhold the affected path; restoring the old allocator requires
   checking its bindings against current evidence.

## Publish or change a stage today

Apply stage 1 separately before adding shared networking to retain the
independent GPU decision. Check `retainsGpuApproval` in the next review.
If `draMigration` appears, [confirm the migration](shared-inventory.md#selective-approval)
only after checking whether GPU-only workloads would lose their
device-plugin resource. A composite offer alone doesn't satisfy today's
single-node renderer.

1. Edit `data.bindings.yaml` in `iha-staged`. Preserve the other entries:
   this is the complete desired set. Replace a changed class ID only after
   verifying its members. Use one entry per class, even when the
   same hardware exposes both shared and composite offers.
2. Run `adapter shared review` with the inventory namespace and kubeconfig.
   Check the selector, membership, blockers, warnings and proposed removals.
   If networking evidence is missing, don't substitute a different strategy.
3. [Apply the reviewed revision and check the catalog](shared-inventory.md#operator-workflow).
   The public catalog contains the approved name and selector. Use a
   [capability export](shared-inventory.md#export-capabilities-for-offline-matching)
   for offline matching and regenerate it after a binding change.
