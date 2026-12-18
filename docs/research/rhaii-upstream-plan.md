# P1-13 · RHAII passive inventory contribution plan

**18 December 2026 · Proposed for maintainer discussion.** Upstream
[`opendatahub-io/rhaii-cluster-validation`](https://github.com/opendatahub-io/rhaii-cluster-validation/tree/76d83b75f5e7c13c0a74e2979011cba9df4c0a13)
and the fork branch `feat/passive-hardware-inventory` share base `76d83b7`
at review time. The owner approved a single fork-only checkpoint:
[collector implementation](https://github.com/thameem-abbas/rhaii-cluster-validation/commit/90ae0bd11666bac977cb0a325683fd4670dfd5e2)
and [fork-only GHCR workflow](https://github.com/thameem-abbas/rhaii-cluster-validation/commit/d25ceadc667b32919e862f4674b54d4bfd62acfd).
Exclude the fork publishing workflow from upstream proposals. No upstream
PR has been opened.

**Publication rule:** keep all four proposals local. Before each PR, present
its scope, diff, test results and target branch for explicit owner approval.
This applies to fork pushes, draft PRs and follow-up changes too. Approval
for one PR does not authorize the next. No PR has been approved for push.

## Start with one design discussion

**Proposed title:** Add opt-in, node-local passive hardware inventory for
GPU and RDMA clusters.

**Problem:** A caller needs all visible hardware relationships before
selecting a workload. Active validation chooses test pairs and may need
devices or traffic. A passive command should return observations even
when the full topology is inaccessible.

**Proposed interface:** `rhaii-validator inventory --node-uid UID --scope guest`
emits a private versioned `NodeHardwareSnapshot` on stdout. The caller
supplies identity. Missing visibility is explicit. No Kubernetes client,
pod creation, device allocation, host mutation or traffic generation in
the collector. Existing checks, pairing and reports retain their behavior.

Ask maintainers to decide:

1. Should the local command and snapshot version live in this repository?
   Who owns schema evolution, optional fields and compatibility tests?
2. Can low-level readers be shared with existing checks without changing
   active validation? Agree on partial-success and missing-identity semantics.
3. Should read-only ACS inspection be optional? Agree on available privilege
   levels and a policy for sensitive identifiers in logs and fixtures.
4. Should the project publish an inventory image, use the existing binary
   with a fixed entrypoint, or leave packaging downstream?

[Upstream issue #53](https://github.com/opendatahub-io/rhaii-cluster-validation/issues/53)
concerns heterogeneous **job expansion**. Link it as related context only;
passive enumeration does not solve scheduling or change RDMA jobs.

## Proposed review sequence

Keep each change buildable and independently testable. Refresh the base
and check for overlapping upstream work before preparing branches.

| Order | Proposed PR | Scope and acceptance |
|---|---|---|
| 1 | Local command and snapshot contract | Split the entry point, minimal observation model and CPU/NUMA reader from `cmd/agent/{main,inventory}.go` and `pkg/inventory/inventory.go`. Include the narrow `.gitignore` correction (`/agent`), help, example and a synthetic fixture. Prove the command runs without kubeconfig and does not start the controller. |
| 2 | GPU, PCI and RDMA enumeration | Add GPU UUIDs, peer matrix, PCI ancestry, PF/VF links and all HCA ports. Extend `inventory_test.go` for partial peers, ANSI output, multi-port functions, hidden netdevices and absent tools. Preserve ties and unknowns. No pairing or scoring policy. |
| 3 | Running-stack observations | Add `pkg/inventory/stack.go` and tests for loaded module versions, bound drivers, verbs association and scoped ACS. Exercise missing procfs, truncated PCI config and cycles. Keep MOFED policy, GPUDirect eligibility and administrator declarations in the adapter. |
| 4 | Optional packaging | Only after agreement, propose the minimal entrypoint, container recipe and build target. Resolve duplicate CLI parsing and CI image ownership first. Keep OpenShift-specific build and launcher examples downstream unless requested. |

Do not include hardware classification, approval storage, Playbooks,
ConfigIQ, catalog matching, cluster publication or active benchmarks in
these PRs. Keep the fork image usable if upstream accepts only the library
or CLI. Record accepted versions and any downstream compatibility shim.

## Evidence and gates

- **Every PR:** check [upstream CI](https://github.com/opendatahub-io/rhaii-cluster-validation/blob/76d83b75f5e7c13c0a74e2979011cba9df4c0a13/.github/workflows/ci.yaml).
  Run `go mod tidy` and review module diffs, `make build`,
  `go test ./... -count=1 -race`, `go vet ./...` and `make lint`
  (CI currently pins golangci-lint v2.15.0). Existing local Go tests and
  vet are not evidence that a future split passes every gate.
- **Isolation:** compare existing CLI help, active check behavior and
  report fixtures before and after. Exercise a missing tool, denied sysfs
  and an incomplete matrix with no API credentials. Verify no fallback
  to active probes or unrequested host access.
- **Janus:** provide an anonymized [guest validation summary](r5-janus-live.md#packaged-collector)
  and synthetic fixtures, not raw logs. Include the isolated network
  limitation, GPU management runtime dependency, visible VF rate caveat,
  unknown physical ACS and exact tested source/image revisions. Replay
  against the final PR commits before claiming results for them.
- **Bare metal:** pending owner access. Follow the [comparison plan](../distributed-inference-inventory.md#bare-metal-replay-plan).
  Start discussion and fixture reviews now; do not claim physical
  qualification from guest results.
- **Consumer regression:** replay the same sanitized snapshots across the
  adapter with and without optional providers. Check unchanged hardware
  counts, incomplete evidence handling and stable identities.

**First handoff:** prepare a local design discussion draft and one synthetic
example for owner review. Track issue/PR links, tested commits,
maintainer decisions and release status in the [working notes](README.md).
