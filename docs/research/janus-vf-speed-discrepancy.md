# Janus H200: why a 200 Gb/s VF carried 386 Gb/s

**17 December 2026 · High confidence in a guest reporting discrepancy;
moderate confidence in a VF-specific representation of the link.** The
strongest clue is `4X HDR`. In NVIDIA's published `2610.0.60` RoCE driver
that is the explicit translation of the **200G four-lane Ethernet
operational mode**, not the fallback for an unknown 400G mode. The likely
input is a VF-visible PTYS operational mask of `0x00001000`. That is a
prediction from source, not a register capture. We cannot yet attribute
it to IBM policy, PF configuration, firmware or a downstream driver change.

## What the measurements settle

Two IBM Cloud `gx3d-160x1792x8h200` KVM guests exposed eight `15b3:101e`
MT4126 SR-IOV VFs each. All 16 showed `200000` Mb/s in netdev sysfs,
`200000Mb/s` full duplex in ethtool and `200 Gb/sec (4X HDR)` in RDMA
sysfs. Reported `mlx5_core`: `2610.0.60`; sampled firmware:
`28.39.3004` and `28.43.2026`. These samples do not establish the firmware
of every port or isolate a firmware regression.

The [six perftest 6.30 runs](r5-janus-live.md#follow-up-single-port-bandwidth-measured)
used host-memory RoCEv2 writes on `mlx5_0`, port 1, GID 3, dual-port off.
They reached **385.97–386.17 Gb/s one way** (mean ≈386,110 Mb/s), reversing
direction between runs. Only the selected HCA transmitted; sender TX and
peer RX deltas agreed within 0.01 GB. The rate still read 200 afterward.
Full duplex does not double one-way capacity, and multiple queue pairs
share the selected port. A hard 200 Gb/s ceiling applying to those writes
during the samples is incompatible with the result. Payload at 96.5% of
400 Gb/s fits a 400G path; it does not prove physical port count, negotiated
speed, sustained entitlement or performance on other ports.

## Source trace

Primary reference: NVIDIA [DOCA 3.6.0 MLNX OFED kernel DKMS source,
2610.0.60-1](https://linux.mellanox.com/public/repo/doca/3.6.0/ubuntu24.04/x86_64/pool/mlnx-ofed-kernel-dkms_2610.0.60-1_all.deb)
(SHA-256 `de7f891cd15fc5d080a232863d3ede745b9592b64f2b666abe8eaf8a348d5dbc`).
Paths below are relative to `usr/src/mlnx-ofed-kernel-2610.0.60-1/`;
`core/` abbreviates `drivers/net/ethernet/mellanox/mlx5/core/`.
This matches the reported driver version, not necessarily the guest's
compiled modules, distro backports or `mlx5_ib` build. Linked Linux v6.18
and NFD v0.18.0 sources are cross-checks, not identified guest versions.

1. **Common input.** `core/port.c:146–158`, `mlx5_query_port_ptys`,
   uses `mlx5_core_access_reg` to read `MLX5_REG_PTYS` for the selected
   local port and protocol. Both consumers request Ethernet (`MLX5_PTYS_EN`)
   through their mlx5 device. These are separate queries of the same kind,
   not independent PHY measurements. Neither obtains a switch reading.
2. **ethtool.** `core/en_ethtool.c:1488–1548,1379–1412`
   ([upstream equivalent](https://github.com/torvalds/linux/blob/v6.18/drivers/net/ethernet/mellanox/mlx5/core/en_ethtool.c#L1103-L1129)):
   `mlx5e_ethtool_get_link_ksettings` checks extended capability, falls
   back to legacy fields if extended admin is zero, then passes the
   operational mask to `get_link_properties`. With carrier, a recognized
   first set bit gives table speed and full duplex
   (`core/port.c:1172–1176,1226–1230,1259–1305`). No table match with
   nonzero `data_rate_oper` gives `100 × data_rate_oper` Mb/s **but leaves
   duplex unknown**. Thus `2000` could explain the number alone, not the
   reported full duplex. Supported and advertised modes are not the
   operational mode.
3. **Netdev and NFD.** Linux [`speed_show`](https://github.com/torvalds/linux/blob/v6.18/net/core/net-sysfs.c)
   calls `__ethtool_get_link_ksettings` and emits `cmd.base.speed` for a
   running interface. [NFD's network source](https://github.com/kubernetes-sigs/node-feature-discovery/blob/v0.18.0/source/network/network.go#L126-L147)
   reads `/sys/class/net/<if>/speed` among its [interface attributes](https://github.com/kubernetes-sigs/node-feature-discovery/blob/v0.18.0/source/network/network.go#L60-L66).
   The [Janus NodeFeature records](r3-janus.md) therefore corroborate
   collection, not physical speed or a PCI-to-interface join.
4. **RDMA.** `drivers/infiniband/hw/mlx5/main.c:442–537,540–592`
   ([upstream equivalent](https://github.com/torvalds/linux/blob/v6.18/drivers/infiniband/hw/mlx5/main.c#L437-L575)):
   `mlx5_query_port_roce` selects extended fields by nonzero extended
   capability, then translates the **whole** operational mask. It initializes
   4X QDR (40 Gb/s); an unrecognized mask leaves that default. A query
   error is returned separately. `drivers/infiniband/core/sysfs.c:278–297`
   calls `ib_query_port` and `ib_port_attr_to_speed_info`
   (`core/verbs.c:246–275` under `drivers/infiniband/`) to format lane
   speed × width. HDR here is an RDMA encoding, not InfiniBand transport.

| Extended Ethernet operational mask | ethtool table (Mb/s) | RoCE RDMA rendering |
|---|---:|---|
| `1 << 12` (`200GAUI_4`, CR4/KR4) | 200000 | 200 Gb/sec (4X HDR) |
| `1 << 16` (`400GAUI_4`, CR4/KR4) | 400000 | 400 Gb/sec (4X NDR) |
| `400GAUI_8` | 400000 | 400 Gb/sec (8X HDR) |

Bit positions: `include/linux/mlx5/port.h:110–114`, `MLX5E_PROT_MASK`.
Even a mask containing both bits 12 and 16 would explain ethtool's
first-bit result but fail RDMA's exact match. Neither a generic 200G
driver maximum nor a missing 400G translation fits both outputs.

## Where the uncertainty remains

IBM's [Hopper 1 profile](https://github.com/ibm-cloud-docs/vpc/blob/master/cn-hopper-1-profile.md)
includes H200 and describes 8 × 400 Gb/s RoCEv2. The [accelerated VM
configuration](https://github.com/ibm-cloud-docs/vpc/blob/master/vsi-profile-details-accelerated.md#vm-configuration)
distinguishes virtio cloud networking from SR-IOV CX-7 cluster VFs backed
by eight dedicated 400G NICs. The specific H200 row says `N/A` for
dedicated cluster bandwidth. Its 200 Gb/s instance cap is not evidence of
a per-VF cluster limit. The VF PCI ID alone does not identify the backing
port or its negotiated mode.

Most likely the function sees a different mode from the physical link,
for example a firmware-provided compatibility value or provider-configured
VF view. No evidence here identifies a specific knob or proves deliberate
masking by KVM. PF/eSwitch scheduling is separate: `core/esw/qos.c:1224–1262`
([upstream](https://github.com/torvalds/linux/blob/v6.18/drivers/net/ethernet/mellanox/mlx5/core/esw/qos.c#L1165-L1208))
programs a vport maximum; neither reporting path reads that maximum as
speed. A different traffic class, longer-term policy or hidden aggregation
remains possible. A guest HCA counter cannot resolve the physical topology.

## Decisive read-only evidence

Request a time-aligned, redacted comparison from IBM/NVIDIA for the tested
attachment at each end, using existing diagnostics where available:

1. Confirm VF → PF → physical port → switch mapping, including any bonding,
   multi-port or split-port arrangement. Compare PF and switch **operational**
   speed, lane count and FEC, plus any existing per-port counter history.
   Separately obtain effective VF/group TX maxima, shaping scope and burst
   policy, and whether IBM synthesizes VF speed.
2. Compare **the response visible to the VF** with PF PTYS, not just PF
   ethtool or a representor. Request legacy and extended `eth_proto_capability`,
   `eth_proto_admin`, `eth_proto_oper`, plus `data_rate_oper`, local port
   and extended-mode support. If direct VF register access is unavailable,
   ask the vendor for the VF-facing response or documented emulation behavior.
3. VF bit 12 alone with PF/switch 400G localizes the discrepancy to the
   VF view; vendor confirmation distinguishes policy from firmware behavior.
   VF bit 16 alone with extended capability/admin and unchanged 200G output
   calls for matching loaded `mlx5_core`, `mlx5_ib`, RDMA core and kernel
   builds to their exact sources and checking port selection. If PF and
   switch also say 200G, reconcile physical fan-out and historical byte/time
   accounting before inferring any single-wire rate.

## Adapter treatment

Retain `200000` Mb/s per guest port with scope, source, timestamp and raw
mode; group derivative observations rather than voting across them. Record
`400000` Mb/s separately as nominal Hopper 1 information. Attach the six
directional payload measurements and their conditions only to the tested
endpoint pair. Flag **measured payload exceeds guest-reported speed** for
review. Leave physical rate and enforced cap unknown. Do not double VF
speeds, extrapolate aggregate or GPU/Multus performance, populate missing
Playbooks reference speeds or make an automatic eligibility decision.
