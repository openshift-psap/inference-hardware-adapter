# R1 · Janus Multus and shared RDMA pod checks

17 December 2026 · **Eight-port host-device, DHCP, SBR and all 128 directed RoCEv2 checks passed.** The [Phase 0](../phase-0-multi-node-manifests.md) networking result supports proceeding to the adaptation study. Host connectivity returned, but NetworkManager runtime state was not identical after teardown.

## Persistent Janus attachments · 17 December 2026

Provisioned `dhcp-host-device-port-1` through `dhcp-host-device-port-8` in the `kimi-k3` namespace after server dry-run. All eight stored CNI configurations matched the requested PCI address, DHCP IPAM, `sbr-v110`, gateway and `addSourceHints: true` on readback. No owner references or resource injection annotations. The workload owns the single shared RDMA request per serving container. Creating the definitions alone does not move interfaces.

| NAD suffix | Pod interface | PCI address | SBR gateway |
|---|---|---|---|
| 1 | rail0 | `0000:a3:00.0` | `10.0.0.1` |
| 2 | rail1 | `0000:ad:00.0` | `10.1.0.1` |
| 3 | rail2 | `0000:b7:00.0` | `10.2.0.1` |
| 4 | rail3 | `0000:c1:00.0` | `10.3.0.1` |
| 5 | rail4 | `0000:cb:00.0` | `10.4.0.1` |
| 6 | rail5 | `0000:d5:00.0` | `10.5.0.1` |
| 7 | rail6 | `0000:df:00.0` | `10.6.0.1` |
| 8 | rail7 | `0000:e9:00.0` | `10.7.0.1` |

Select the same eight mappings on leader and worker. These persistent definitions use the earlier test chain with stable names; the 128-path result below was obtained with temporary definitions, not a new serving run. Recheck PCI mappings, DHCP daemon, SBR installation and exclusive port availability on replacement nodes.

## Eight ports · live result

Run `iha-eight-8495bbb` used two pods, one per idle H200 VM, with the pinned Kimi runtime, **one** shared `nvidia.com/roce` unit per pod, no GPUs and the same eight namespace-local NADs. For `rail0` through `rail7`, the PCI bus bytes were `a3 ad b7 c1 cb d5 df e9`, respectively. Each NAD used the host-device/DHCP chain below, with its own `10.<rail>.0.1` gateway. The active host DHCP peers matched these addresses.

| Check | Observed |
|---|---|
| Addressing and identity | All 16 attachments regained the host IPv4 leases in the pod, MTU 9000. HCA discovery via PCI resolved `mlx5_7` through `mlx5_0` in reverse rail order on both VMs. All 16 GID index 3 entries matched the local IPv4 address, netdevice and RoCEv2 type. |
| Routing | Each pod used source tables 100–107 and retained `eth0` as the main default. All 64 source/destination route lookups per pod selected the intended interface, with the expected gateway for off-subnet destinations. |
| TCP | Each direction passed eight automatic-source and eight source-bound same-subnet echoes, plus a primary-network echo. |
| RDMA | `ibv_rc_pingpong` with GID 3, 10 iterations per ordered pair. Both processes had to succeed and report the matching local and remote GIDs. Each VM initiated 64/64 successful tests: eight same-subnet and 56 cross-subnet. Total 16/16 same-subnet and 112/112 cross-subnet. |
| Cleanup | Deleted two pods and eight NADs; zero run-labeled objects remained. Both nodes Ready with eight GPU and eight shared RDMA units advertised per node. All ports ACTIVE, original interface names, IPv4 addresses, MTU, connected prefixes and host default routes restored. |

**Restoration caveat:** 13 of 16 NetworkManager connection UUIDs and corresponding IPv6 link-local addresses changed; all 16 connected IPv4 route metrics changed. The active profiles were runtime files under `/run`. Do not depend on stable profile UUIDs or route metrics across host-device teardown. Review host policy before repeated deployments. No manual host reconfiguration was performed.

This establishes all-to-all **host-buffer connectivity** for these endpoints on this run, not GPU-buffer reachability, bandwidth, GPU alignment or KServe inference. Shared RDMA units do not enforce exclusive ownership of host-device interfaces.

## Port 8 · live result

After confirming idle GPUs, no active workload claims or RDMA contexts and only NetworkManager DHCP sockets on the target NICs, one pod per VM used the same namespace-local NAD, the pinned Kimi runtime, one shared `nvidia.com/roce` unit and no GPUs. The Multus selection named the interface `rail7`. Tested CNI configuration (run name shortened):

```json
{
  "cniVersion": "0.3.1",
  "name": "port8",
  "plugins": [
    {"type": "host-device", "pciBusID": "0000:e9:00.0", "ipam": {"type": "dhcp"}},
    {"type": "sbr-v110", "gateways": ["10.7.0.1"], "addSourceHints": true}
  ]
}
```

- DHCP returned the original per-VM IPv4 addresses on `rail7` with MTU 9000. Both pods kept the default route on `eth0`. Table 100 selected the configured gateway for a source-bound off-subnet route lookup. This was not an off-subnet data transfer.
- TCP echo passed both ways with automatic and explicit `rail7` source selection, and separately over the primary pod network.
- The first verbs attempt used an incorrect ordinal (`mlx5_7`) and failed to transition the queue pair. Resolve `/sys/bus/pci/devices/0000:e9:00.0/infiniband` and check the GID netdevice instead. On both nodes `mlx5_0`, port 1, GID index 3 mapped to `rail7` and its DHCP IPv4 address as RoCEv2. Run `iha-port8-1bd432a` passed `ibv_rc_pingpong` for 10 iterations in each client/server orientation. This checks host-buffer connectivity, not throughput or GPUDirect.
- After both attempts the temporary pods and NADs were removed. Verified both original host interface names, NetworkManager profile UUIDs, IPs and IPv4 routes including metrics. Both ports were ACTIVE and MTU 9000 after cleanup.

## Earlier IPVLAN baseline

Two temporary pods, one per H200 VM, used the pinned Kimi-K3 RHOAI runtime image (`6685c883…`), no GPU requests, one `nvidia.com/roce` request/limit each and one namespace-local Multus IPVLAN L2 NAD each. The parents differed by VM. These were discovery pods, not serving replicas.

Separately, a read-only check of the installed `v3-6-0-kserve-config-llm-worker-pipeline-parallel` preset found `vllm serve`, `--nnodes`, `--node-rank` and `VLLM_ADDITIONAL_ARGS` on both roles, plus `--headless` and LWS variables on the worker. This confirms the preset exists, not that the controller admitted the recipe. [R2](r2-kserve.md) explains why the differing parent names matter: both roles can inherit the same Multus selection.

| Check | Result |
|---|---|
| IPVLAN with empty IPAM | Both sandboxes failed during Multus setup (`no plugin name provided`). |
| IPVLAN with static test-only IPv6 ULA /128 addresses | Both pods completed. Multus reported `eth0` and `rail0`; `rail0` MTU was 9000. No cross-node traffic was tested. |
| Verbs exposure | Both pods saw eight uverbs devices and `rdma_cm`. All eight `ibv_open_device` calls succeeded per pod; port 1 reported ACTIVE for each. |
| Association | Only one HCA on each VM reported `rail0` in its port-1 GID netdevice table (`mlx5_0` on one, `mlx5_7` on the other). A device handle is not an attached network path. |
| Cleanup | Both attempts' pods and NADs were removed; the namespace had no remaining test-labeled pods or NADs. |

The synthetic addresses are not a production IPAM proposal. [R3](r3-janus.md) identifies a possible cloud restriction on secondary IPs. Confirm the supported addressing and parent-interface strategy before expanding to all eight ports. Verify pod GIDs against the recipe, approved NADs on every participating port, and directional RDMA connectivity between test pods. If eight ports participate on both nodes, all-to-all means 128 directed combinations. No inference, GPU alignment, GPUDirect or bandwidth claim follows from this test.

## Background · Janus host-device handoff

**Side-by-side installation (Dec 17):** installed `/var/lib/cni/bin/sbr-v110` on the two current Janus H200 MachineSet members after checking GPU and RDMA usage. The temporary installer selected GPU workers by role and instance type and required exact equality with the MachineSet's running Machine `status.nodeRef` UIDs before writing. The MachineSet label is on Machines, not Nodes. No node or MachineSet labels were changed. A nonprivileged attempt could not access the host directory; the temporary privileged installer was removed after copying. Replacement nodes need a fresh installation.

Both nodes reported v1.10.0 and SHA-256 `cb48510e88b1e5c0479212e0a82149bd8a73031a37c271f3f7a8391a6df5f218`. The managed `sbr` checksum was unchanged. Use `type: sbr-v110` with upstream field names for the Janus test NAD. No interfaces were moved or routes changed during installation.

The supplied three-node H100 example chains `host-device` with DHCP and a custom SBR binary. Use it as a design reference, not evidence of the binaries installed on Janus. A read-only comparison of `dra.net` ResourceSlices found 16 distinct IPv4 addresses across eight /16 networks. Each VM exposes the same eight PCI addresses, with a matching subnet for each corresponding PCI position despite different interface names. Only eight of 64 cross-VM interface pairs share a subnet. This describes addressing, not connectivity. [IBM's FAQ](https://github.com/ibm-cloud-docs/vpc/blob/master/cn-faq.md) describes cross-subnet routing requirements; the [Hopper 1 profile](https://github.com/ibm-cloud-docs/vpc/blob/master/cn-hopper-1-profile.md) excludes secondary IPs.

| Binary | Static gateway | Destination-only traffic |
|---|---|---|
| Supplied `sbr-custom` | `gateway: "10.7.0.1"` | `preserveDefaultRoutes: true` |
| Upstream `sbr` with [PR 1217](https://github.com/containernetworking/plugins/pull/1217), including [v1.10.0](https://github.com/containernetworking/plugins/blob/v1.10.0/plugins/meta/sbr/main.go) | `gateways: ["10.7.0.1"]` | `addSourceHints: true` adds preferred sources to connected subnet routes in the main table. It does not promise to preserve arbitrary default routes. |

Use one NAD per participating port. The Janus DHCP DaemonSet was ready on 8/8 nodes; that does not prove successful leases in a pod.

**Installed binary check (Dec 17):** both GPU nodes exposed only `/var/lib/cni/bin/sbr` under `sbr*` through the DHCP DaemonSet's host mount. Both had SHA-256 `653dc776d0bcbe5b6b2f293a0f0a8d7759f4f827b541ecf4286acda915a20253`. The banner reported `version unknown`; embedded Go metadata identified `github.com/containernetworking/plugins` at `v0.0.0-20261103175546-f9ec6aa5caa0` (`vcs.modified=false`). The hash-verified binary contained the `table` and `prevResult` JSON tags but neither `gateways` nor `addSourceHints`, nor the custom `preserveDefaultRoutes` field. The installed build lacks the required upstream options. CNI protocol versions are not plugin release versions.

For the example port 8, the Janus guests expose `enp233s0` and `dev21` respectively at `0000:e9:00.0` on the same `10.7.0.0/16` subnet. The [OpenShift host-device source](https://github.com/openshift/containernetworking-plugins/blob/release-4.22/plugins/main/host-device/host-device.go) supports `pciBusID`, a candidate for a single NAD shared by both roles. Its config does not declare `isRdma`; verify verbs access separately. Confirm the actual per-subnet gateways with the administrator. Do not infer `.1` from the prefix alone.

Unlike IPVLAN, `host-device` moves a real interface into the pod network namespace. Require an approved maintenance window or reserved nodes, no competing NIC consumers, and a restoration procedure before testing. Start with one port per VM, verifying DHCP, source-bound and destination-only routes, preservation of primary pod networking, GIDs and restoration of the host interface, addresses and routes after pod deletion. Then extend to all eight attachments.

Reconcile the site's CNI and parent selection, reserved-address handling, route ownership and cleanup, shared resource writer and RoCEv2 GID selection before additional pod tests. Do not reuse an active host IP or move a host interface on the strength of PCI symmetry. Run the field-by-field adaptation study only after the pod path is established.
