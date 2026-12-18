# Janus · passive inventory validation

**17 December 2026 · Live observations, offline collector replay.** Both
IBM Cloud H200 VMs exposed the necessary data through existing operator
containers. The collector binary was not installed on the nodes. This tests
the parsing and adapter handoff, not single-container access or bare metal.

1. Resolve the two Kubernetes Node UIDs and their existing GPU driver and
   host-network OFED pods. Verify Node and pod identities again after capture.
2. Capture the exact GPU CSV and `nvidia-smi topo -m` output from the driver
   containers. Read selected NUMA files, PCI paths and RDMA port files from
   the OFED containers. No new GPU requests, network tests or resource changes.
3. Replay the unedited command output and equivalent sysfs tree through the
   fork's Go collector using a temporary test harness. Retain the original
   capture timestamp, Node UID and `guest` scope. Keep identifiers private.
4. Pass both snapshots to `adapter discover` with the Kimi-K3 artifact and
   persistent project NADs. Supply the prior eight-port replay policy, one
   shared unit per pod and the previous all-to-all declaration. Supply neither
   domain sizes nor target rates manually.

| Per guest | Observed |
|---|---|
| CPU | Two NUMA nodes, CPUs 0–79 and 80–159, local/remote distance 10/20 |
| GPUs | Eight H200s; four per NUMA domain; 143,771 MiB reported per GPU |
| GPU peer matrix | 56/56 directed off-diagonal entries `NV18`; one eight-GPU domain |
| RDMA | Eight active Ethernet RDMA ports, each reporting 200,000 Mb/s; four per NUMA domain |
| PCI locality | Eight distinct roots shared between GPU and NIC observations, guest scope only |

The first replay failed on both guests: NVIDIA underlined the topology
header with ANSI formatting even through a pipe. The corrected parser
recognized the complete matrices and produced zero collection issues.
The driver container could not resolve all GID netdevice names; the existing
host-network OFED container could. See [permissions](../permissions.md).

The adapter matched both node UIDs and all eight project port mappings.
The generated candidate still requires exclusive-port confirmation and
administrator approval. The source's missing per-port speed remains a warning.
This does not establish the GPU form factor independently, prove GPUDirect
eligibility, or replace a fresh connectivity check after network changes.
