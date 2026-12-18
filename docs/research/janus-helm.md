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
`0.1.0-alpha.1`. This installation remains deployed. Bootstrap and the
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
