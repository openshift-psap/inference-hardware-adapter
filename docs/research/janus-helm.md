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

**Remaining qualification:** run the optional suspended refresh template
with a published digest-pinned adapter image, verify publisher and launcher
permissions separately, and repeat the runbook with a second operator.
Keep fresh hardware collection and serving workloads out of the benchmark window.
