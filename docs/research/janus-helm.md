# Janus · Helm lifecycle smoke test

**18 December 2026 · Passed on OpenShift 4.22.22 with Helm 4.2.2.**
The test used a dedicated disposable namespace and synthetic inventory,
approval, draft and catalog records. No benchmark namespace or live
inventory was used. Both bootstrap Jobs were scheduled on a CPU-only
worker with no extended resources. No GPU, RDMA or Multus requests,
host networking, collector runs or active tests.

## Tested artifacts

- [Installation chart](../../deploy/README.md) `0.1.0-alpha.1`, app `0.1.0a1`.
  Tested local archive SHA-256:
  `d71bb36d63a20956f13991e89ad5c768d939fdf748a28025a3d7848bc162fc8f`.
- Temporary chart `0.1.0-alpha.2-smoke`: same templates, different chart
  version and a new consumer RoleBinding. This exercised Helm revision
  handling and RBAC changes, not an application or document schema migration.
- `refresh.enabled: false`. For both installs set the Helm
  `nodeSelector` value to `kubernetes.io/hostname` with the hostname of a
  verified non-GPU worker. The selector applies only to the chart's Jobs.

## Results

| Step | Observation |
|---|---|
| Install revision 1 | Hook initialized three ConfigMaps. `adapter shared catalog` read an empty catalog. Temporary Job, service account and bootstrap RBAC were cleaned up. |
| Seed test data | Inserted a synthetic approved binding, a different pending proposal and a catalog selector matching no real nodes. Captured all three UIDs and full `.data` values. |
| Upgrade revision 2 | Consumer RoleBinding added. All three UIDs and data values unchanged. |
| Restricted consumer | Impersonated service account authorization checks allowed `get` on `iha-catalog`. Denied private inventory and draft reads, ConfigMap list, catalog update, Node list and pod creation. |
| Roll back to revision 1 | Consumer catalog access removed. All three UIDs and data values unchanged. |
| Uninstall, reinstall, uninstall | Existing documents were skipped by the second bootstrap. All three UIDs and data values unchanged at each step. |
| Cleanup | Confirmed both bootstrap Jobs completed on the intended worker. Removed only the disposable namespace after checking identity and contents, then confirmed absence. |

## Clean administrator install

On 18 December 2026, installed release `iha` revision 1 in the new
`inference-hardware` namespace from clean public commit `316f939`, chart
`0.1.0-alpha.1`. This installation was later upgraded in place. Bootstrap and the
manually launched refresh ran on CPU-only workers. The CronJob remains
suspended. The refresh used the public adapter image at
`sha256:c8d9d733bd5d22b38d5c33076d07b264206e44e81692879f5b113c968b2fe5c4`
under `restricted-v2`, with no GPU or RDMA requests or secondary attachments.

The installer provisioned separate editor, reviewer and consumer service
accounts. In addition to the chart's subject bindings, the reviewer needed
the refresh reader ClusterRole and the project NAD reader Role. All 28
allow/deny checks passed using service account impersonation. The reviewer
imported two earlier snapshots after verifying both Node UIDs. The editor
staged the proposed eight-port mapping. The refresh Job rechecked live API
facts and preserved the staged document byte-for-byte. No new hardware
collection or active validation was performed.

**Original install (`316f939`):** the consumer read an empty catalog.
The proposed all-to-all declaration references earlier evidence. The
operator has not confirmed exclusive access to the eight host-device
interfaces; `exclusivePorts: false` therefore prevents publication.
`unconfirmed_fabric_or_ownership` is a declaration check, not a live
contention measurement. No approval or workload was submitted. A second
human operator rehearsal and restricted collector launcher test remain open.

## Whole-node policy review

On 18 December the reviewer identity ran `shared review` against the same
staged `h200-8-roce` proposal with two CLI versions. `316f939` reported
`unconfirmed_fabric_or_ownership`. The working tree returned no blockers and
one `external_nic_coordination` warning. Both saw one shared RDMA unit per
pod. The [updated policy](../hardware-inventory-contract.md#shared-rdma-versus-sr-iov)
relies on full dedicated GPU allocation to exclude competing GPU replicas.
This was a read-only comparison, not a publication, new hardware capture
or proof of NIC availability. Upgrade the pinned refresh image alongside
the CLI before applying a proposal under the new policy.

## Alpha 2 publication

**18 December 2026 · Live, passive only.** Release `iha` in
`inference-hardware` was upgraded to revision 2, chart `0.1.0-alpha.2`, app `0.1.0a2`,
[adapter commit `6c0a2c7`](../publishing.md#janus-alpha-2--18-december-2026).
The upgrade preserved all three inventory ConfigMap UIDs and data. No
serving workload, active network validation or GPU-buffer test was launched.

1. **Collect.** The restricted launcher used the [published fork](../publishing.md#passive-collector)
   on both H200 guests. It could create/get/delete collector pods and read
   logs but not exec, list pods, patch nodes, access private inventory or
   create pods in the inventory namespace. Temporary collection pods,
   namespace and launcher grants were removed. The earlier private image
   and new public image produced identical GPU, port, stack, NUMA and issue
   records. Each guest showed 8 H200s, one NVLink domain, 56 directed NV18
   links and 8 active 200 Gb/s Ethernet RDMA ports. Isolated networking still
   hid the host netdevice aliases. No physical-host inference follows.
2. **Review.** The reviewer imported both fresh snapshots. No provider
   failed. All eight composite endpoint pairs per node matched the observed
   PCI identities; this was not a composite allocation test. The pending
   mapping had zero blockers and the `external_nic_coordination` advisory.
3. **Apply.** The administrator explicitly confirmed SXM, the whole-node
   mapping, one shared RDMA unit per pod, eight project NADs and the prior
   reachability evidence. The reviewer applied that exact digest. A
   restricted consumer read `h200-8-roce` and its selector. This is a
   shared publication, not local class approval or a workload reservation.
4. **Refresh.** A manual Job from the suspended template ran under
   `restricted-v2` on a CPU worker using the published alpha 2 digest.
   It retained the approved class, the catalog revision and the byte-exact
   draft. Repeat review returned `unchanged`. Automatic refresh stays off.
5. **Match.** The reviewer initially received `platform_unverified` because
   DataScienceCluster listing was denied. The [reviewer-only grant](../../examples/rbac/rhoai-reviewer.yaml)
   resolved this. Reviewer and operator reports matched exactly. The
   reviewer cannot patch DataScienceClusters; editor, consumer and refresh
   identities still cannot list them.

For the 19-entry Playbooks export at `677ce00`, the shared matcher returned
three compatible RHOAI 3.6 entries, one older 3.5 suggestion with a warning,
three indeterminate and twelve unsupported. Distributed screening still
requires a recipe-specific binding and complete reference network metadata.
The earlier launcher and reviewer checks used service account impersonation;
a second human operator rehearsal remains open.

## Alpha 3 infrastructure metadata

**18 December 2026 · Live.** Upgraded `iha` in `inference-hardware` to
revision 3, chart `0.1.0-alpha.3`, app `0.1.0a3` ([image pin](../publishing.md#janus-alpha-3--18-december-2026)).
Helm preserved all three document UIDs and contents. The editor added
only `infrastructure.provider: ibmcloud` to `h200-8-roce`. The reviewer
verified the edit against the prior decision and applied the reviewed digest.

The consumer read `ibmcloud`, `gx3d-160x1792x8h200` and `virtual-machine`.
The manual CPU refresh under `restricted-v2` preserved the new catalog
byte-for-byte. The selector, resource quantities, NAD mappings, saved
snapshots and all 19 recipe outcomes matched the baseline. Repeat review
reported `unchanged` with no blockers. No new permissions were granted:
the restricted reviewer and refresh identity used Node provider schemes.
The CronJob remains suspended. No GPU collection or benchmark was run.

## Project-specific binding review

**20 December 2026 · Read-only.** Used the working-tree resolver with the
restricted reviewer identity, the live alpha 3 publication, project
`kimi-k3` and the existing 19-entry export. CLI and loopback HTTP results
agreed. All three indeterminate distributed entries lost `missing_binding`;
all still required source network metadata. The exact version and older
version suggestion counts were unchanged.

For [explicit Kimi-K3 replay](../shared-inventory.md#reviewed-legacy-kimi-k3-replay),
both roles used eight dedicated GPUs, one shared RDMA unit and eight
ordered host-device NADs. The reviewed object had 16 changes relative
to the Playbooks source. Compared with the [Phase 0 target](../../fixtures/kimi-k3/rhoai-3.6/janus-shared-rdma.yaml),
the only differences were the approved GPU product and count selector
terms on each role. The rendered YAML parsed back to the HTTP manifest and
matched its canonical digest. Missing reference speed and coordination of
other NIC users remained warnings. No Helm upgrade, approval change,
hardware collection, benchmark or model deployment was performed.

## Composite target replay

**20 December 2026 · Read-only cluster checks, in-memory alternative.**
Janus's pod admission webhook mapped `composite.dra.io/gpu-nic-pair` to
`composite-gpu-nic-pair`. Driver configuration referenced `gpu.nvidia.com`
and `dra.net` with a PCIe-root match. The [reference mutator](https://github.com/openshift-psap/composite-dra-driver/blob/a82213117df0a9f3633d492519233cd43c37cba0/pkg/webhook/mutator.go#L157)
reads container resource requests. Administrator inspection of the webhook
and driver configuration is separate from recipe resolution.

The reviewer replayed `compositeRoce` against live offers using private
copies of the three ConfigMaps, simulating review and publication entirely
in memory. Kimi-K3 with the reviewed eight-port replay retained eight pair
units per role. Only namespace and the two node selectors differed from the
source. No NAD lookup, component device requests, additional claims or
network annotations were needed. The reference speed warning remained.
The three live ConfigMaps were unchanged. No pod admission, scheduling,
device preparation or data transfer was exercised.

## Alpha 4 resolver upgrade

**20 December 2026 · Live.** Upgraded `iha` to Helm revision 4, chart
`0.1.0-alpha.4`, adapter `0.1.0a4` ([published image](../publishing.md#janus-alpha-4--20-december-2026)).
The administrator chose to retain `sharedRoce`. Helm preserved the UIDs
and data of all three inventory ConfigMaps.

A manual refresh on a CPU worker under `restricted-v2` ran the pinned image.
Stored snapshots, applied decision, staged YAML and consumer catalog were
unchanged afterward. The CronJob remained suspended. The restricted reviewer
reproduced the same 19-entry project match report before and after refresh.
The explicit Kimi-K3 eight-port replay used `shared-roce`; its YAML matched
the reviewed digest and differed from Phase 0 only by the four GPU selector
additions. External NIC coordination and unknown reference speed remained
advisories. No model deployment, hardware collection or composite allocation
was performed.
