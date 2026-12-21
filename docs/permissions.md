# Permissions by component and check

Use the row for the operation being run. These are separate identities and
access paths, **not one role to grant to the plugin**. The local preview runs
with the operator's chosen kubeconfig. Its browser is not a per-user Kubernetes
proxy. No component here needs cluster-admin for ordinary inventory reads.

## Adapter and Playbooks preview

[Capability export](shared-inventory.md#export-capabilities-for-offline-matching)
uses the shared reviewer reads, including unfiltered Node list for placement
and DataScienceCluster discovery for platform evidence. It writes no cluster
objects. Offline `match` and match-only `serve` require only local read access
to the capability file and recipe catalog, with no Kubernetes permissions.

Resolving additional [placement terms](shared-inventory.md#narrow-placement)
uses one additional paginated, unfiltered core `nodes` **list** per review
or catalog screen, shared across its entries. This distinguishes partial
overlap from a subset. Only the operator-side resolver reads Node objects;
the consumer still needs no Node access. The report exposes effective
selectors and aggregate facts, not a list of matching Node identities.

| Operation | Kubernetes API access | Local access and behavior |
|---|---|---|
| Build Playbooks site; offline `check`, `render`, `preview`, `serve` | None | Read trusted catalog, bindings and manifests. Build writes local files. Server binds loopback. No cluster fallback. |
| [Class discovery](classes.md) | Required: core `nodes` **list**. Optional cluster-wide **list** on `nicclusterpolicies.mellanox.com`, `sriovnetworknodestates.sriovnetwork.openshift.io` (all namespaces) and `resourceslices.resource.k8s.io` (v1). | Optional local snapshot reads. Missing provider access is reported separately. No NAD, pod, claim or write permissions needed. |
| [Class review API](classes.md#class-review-api) | Same operator reads as class discovery on each GET. No browser Kubernetes credentials. | Operator-selected snapshots loaded at startup. Local, same-origin, read-only administrator view. |
| [Class approvals](classes.md#local-hardware-approval) | `classes approve` repeats class discovery reads. `classes revoke` needs no API access. | CLI writes private local decisions. `classes discover` and `classes serve` read them. No cluster or deployment grants. |
| [Catalog matching](classes.md#catalog-wide-matching) | Class discovery reads, plus **get** on `/apis/datasciencecluster.opendatahub.io` and cluster-wide **list** on `datascienceclusters.datasciencecluster.opendatahub.io` when screening RHOAI entries. Denial leaves the platform unknown. | Read operator-selected catalog, local snapshots and class decisions. No CSV, project NAD, approval write or deployment permissions needed. |
| `discover` or `inventory` for GPU classes | Core `nodes`: **list**, cluster-wide | Reads GFD labels, Node readiness, allocatable resources and Node UIDs. A label selector narrows the query, not the RBAC grant. |
| Networked binding (additional) | `k8s.cni.cncf.io` `network-attachment-definitions`: **list** in the target project | Checks configured CNI, PCI mapping and resource-injection annotations. The list grant exposes all NADs in that namespace. |
| Shared RDMA discovery and recheck of `DiscoveredBinding` (additional) | `mellanox.com` `nicclusterpolicies`: **list**, cluster-wide | Reads the shared plugin pool and policy revision. No policy access for a non-networked profile or manually supplied `StaticBinding`. |
| `discover --snapshot` or `inventory --rhaii-report` | No additional API access | Read private local files. Node-bound evidence requires the current UID set. Legacy reports are diagnostic only. |
| `locality --snapshot` | None | Read saved JSON snapshots and write a diagnostic matrix to stdout. No live identity check or approval. |
| `discover --gpu-validation` | No additional API access beyond ordinary discovery | Read private pre-test snapshots, stack review and directional GPU results. No benchmark execution. |
| `approve` | Same reads as `inventory` for that binding, repeated after interactive confirmation | Write a private approval under the operator's local config directory. No labels, policies or ConfigMaps written. |
| `revoke` | None; kubeconfig path identifies local scope | Read the profile and update the local decision. No Kubernetes permission revoked. |
| Live `check`, `render`, `preview`, `serve` | Same reads as `inventory` for every selected binding | Read local decisions. Each live API request reevaluates inventory. No dry-run, create, update or delete operation. |
| Browser viewing the local preview | None | Same-origin GETs only. Do not expose this single-operator tool as a shared service. |

Source: [Kubernetes reader](../src/inference_hardware_adapter/inventory.py),
[discovery](../src/inference_hardware_adapter/discovery.py),
[local decisions](../src/inference_hardware_adapter/approvals.py).
The provider issues collection GETs via `oc` or `kubectl`; the matching RBAC
verb is **list**, not `get`. Missing or denied reads must not become zero
hardware or an implicit offline success. The CLI does not require access to
Secrets, `pods/exec`, Jobs, Node writes, SCC administration or impersonation.

### Shared inventory

Class discovery optionally reads `config.openshift.io/v1` `infrastructures`
**get** on the named `cluster` object. When unavailable, the existing Node
list can establish the infrastructure provider from consistent `spec.providerID`
schemes. No extra permission is needed by a catalog consumer.

For RHOAI recipe matching, the optional [release-reader example](../examples/rbac/rhoai-reviewer.yaml)
grants only cluster-wide `list` on DataScienceClusters to `iha-reviewer`
in `inference-hardware`. This reveals whole objects, not only version fields.
API group discovery was already permitted on Janus. Adjust the subject and
binding name before using this example elsewhere. This grant is separate from
Helm and is not needed by the refresh, editor or catalog reader identities.

For [Helm installation](../deploy/README.md), the installer manages Helm
release storage (Secrets by default), namespace creation if requested,
Roles, optional RoleBindings and hook ServiceAccount, Role, RoleBinding and
Job lifecycle. RBAC escalation/binding checks apply. The bootstrap identity
can **get** the three named ConfigMaps and **create** ConfigMaps in the release
namespace (Kubernetes cannot restrict create by `resourceNames`). It cannot
edit existing state. Hook cleanup is requested after completion.

Enabling the suspended refresh job additionally requires the installer to
manage its ServiceAccount, client ConfigMap, CronJob, ClusterRole and
ClusterRoleBinding, plus Role/RoleBinding pairs for each configured NAD
project. Its service account gets only class discovery lists, NAD lists in
those projects, and **get/update** on `iha-inventory` and `iha-catalog`.
Launching a manual refresh requires **get** on CronJobs and **create** on
Jobs; following logs requires **get** on Jobs and `pods/log` and **list**
and **watch** on pods. Restrict Job creation to trusted operators since
workloads can select service accounts in that namespace.

See [operator workflow](shared-inventory.md) and [namespaced Roles](../deploy/shared/roles.yaml).
Installation requires `create` on ConfigMaps and Roles plus permission
to grant the listed verbs. Assign RoleBindings separately. Restrict the
namespace: private snapshots contain hardware identifiers and a principal
able to create arbitrary pods there may be able to mount private ConfigMaps.

| Operation | Access in the inventory namespace | Other reads |
|---|---|---|
| Edit draft | `iha-binding-editor`: `get`, `patch`, `update` on `iha-staged` only | None |
| `shared review` | `get` on `iha-staged` and `iha-inventory` | Class discovery plus NAD list in each referenced RoCE project |
| `shared apply` | `iha-publisher`: `get` on all three; `update` on `iha-inventory` and `iha-catalog` only | Same as review |
| `shared refresh` | `get` and `update` on generated inventory and catalog only | Class discovery, NAD lists for applied network references, local snapshot files if supplied |
| `shared catalog` | `iha-catalog-reader`: `get` on `iha-catalog` only | No Node or project reads |
| `shared match`, `shared render`, `shared serve` | `get` on generated inventory and catalog | Class discovery, applied project NADs, runtime-version lookup and trusted local Playbooks export. No staged document access, cluster writes, pod creation or workload submission. The HTTP server uses the operator's identity. |

### Check the current operator's permissions

Use the intended kubeconfig and namespace. These optional `can-i` commands
submit SelfSubjectAccessReviews; they are not part of the GET-only collector.

```sh
oc auth can-i list nodes
oc auth can-i list network-attachment-definitions.k8s.cni.cncf.io -n "$PROJECT"
oc auth can-i list nicclusterpolicies.mellanox.com
```

## RHAII passive collection

The fork's `rhaii-validator inventory` command uses local read access only.
There is no Kubernetes client call, automatic installation or GPU allocation.
The collector must run in an environment that already exposes the devices.

| Check | Required visibility | If absent |
|---|---|---|
| Node identity | Trusted operator supplies Node UID and scope. Obtaining a UID separately requires core `nodes` **get** for a named node or **list** for enumeration. | Diagnostic only; no hostname-only join. |
| GPU identity and capacity | Executable `nvidia-smi`, compatible NVIDIA management libraries, readable GPU management devices | No verified GPU rows. |
| GPU peer topology | Same driver visibility, `nvidia-smi topo -m` covering every GPU | Missing peer evidence is not an isolated GPU or a full domain. |
| CPU and NUMA | Read `/sys/devices/system/node/node*/{cpulist,distance,meminfo}` | Preserve incomplete information. |
| PCI and PF/VF identity | Read and follow sysfs PCI symlinks, `numa_node` and `physfn` where available | Do not infer NUMA 0, PF identity or physical host wiring. |
| GPU and RDMA stack | Read `/proc/sys/kernel/osrelease`, `/proc/driver/nvidia/version` and `/sys/module/{nvidia,nvidia_peermem,mlx5_core,mlx5_ib,ib_core,ib_uverbs}/{initstate,version,srcversion}` | Missing or non-live evidence cannot confirm the stack. |
| Bound driver and verbs | Resolve PCI `driver` links and read `/sys/class/infiniband_verbs/uverbs*/ibdev` | Unknown association; no verbs device open required. |
| PCIe ACS | Optional read-only access to ancestor PCI `config` extended headers and ACS control bits 2–3 | Unknown on short or inaccessible reads. Guest visibility cannot establish physical settings. No extra privilege requested. |
| GPUDirect stack review | Local read of trusted build metadata and snapshot-pinned YAML. No extra Kubernetes calls by the adapter. | Without independent build evidence, OFED provenance is unknown. |
| RDMA ports | Read `/sys/class/infiniband/*/{device,ports/*}` including state, rate, link layer and GID netdevices | Netdevice names can be hidden outside the device's network namespace. Never infer one from an ordinal. |

Snapshots contain infrastructure identifiers. Use private storage, for example
`umask 077`, and do not copy raw files into the dashboard build or Git.
Local file access and Kubernetes RBAC are independent: a Node list grant
does not expose sysfs, and host visibility does not authorize publication.

### Packaged collector

In addition to ordinary discovery reads, `discover --collect-image` requires
core `nodes` **get** cluster-wide for UID rechecks and a namespaced
[launcher Role](../deploy/collector/role.yaml) for the invoking operator:
core `pods` **create/get/delete**, `pods/log` **get**. The role applies
to all pods in that namespace; use a dedicated namespace. No `pods/exec`,
Jobs, pod list/watch or SCC modifications are needed for this flow.

The pod service account needs image pull access, no Kubernetes API verbs
or token. OpenShift must allow `restricted-v2` and the selected RuntimeClass.
The pod drops all capabilities, disables privilege escalation, runs non-root
with RuntimeDefault seccomp, uses a read-only root filesystem, isolated
networking and no volumes. It requests CPU and memory only. NVIDIA management
visibility is sensitive even under this SCC. Protect pod logs, any log
forwarding destination and the local snapshots. Build permissions are separate
and documented in the RHAII fork under `deploy/inventory/README.md`.

### Composite preparation test

The [live composite checks](research/janus-composite.md#multi-pair-results) used cluster-wide
Node, Pod, ResourceSlice and ResourceClaim reads for idle checks and identity
matching. It inspected DeviceClasses, the MutatingWebhookConfiguration
and composite driver Deployment, DaemonSet and ConfigMaps separately.
In the test project the operator needed Pod create/get/list/watch/delete,
`pods/exec` create (client-dependent get), events list, and ResourceClaimTemplate
get/list/delete to verify and clean up the generated template. The installed
webhook and drivers managed claims. Host baseline checks used operator-pod
exec in the GPU and network driver namespaces. These diagnostic permissions
are separate from normal adapter and consumer RBAC. The test Pod used no
API token.

### Separate active Janus GPU-buffer test

The lab launcher used core `nodes` **get/list**, cluster-wide `pods`
**list** for idle checks, and namespace-scoped `pods` **create/get/list/watch/delete**
and `pods/exec` **create** (client-dependent **get**) to run perftest and
read counters. Read-only GPU and OFED preflight also used operator-namespace
pod exec. The pods needed host networking admission, one dedicated GPU and
one shared RDMA allocation each, CUDA and verbs device access, sufficient
locked memory and peer connectivity. No API token, privileged container or
hostPath was required. Node taint administration requires **get/patch** on
nodes separately; collector tolerations require no node writes.

### Temporary collector pods on Janus

For the [stack cross-check](research/r5-janus-live.md#passive-gpudirect-stack-check)
the lab operator additionally used cluster-wide **list** on `nicclusterpolicies.mellanox.com`
and `clusterpolicies.nvidia.com`, **list** on core pods across namespaces for
device-request checks, and **get** on pods plus **create** on `pods/exec`
(client-dependent **get**) in `nvidia-network-operator` to read `modinfo`
and running module metadata. These diagnostic privileges are separate from
collector access. The harness can also **list** core events in the test
namespace on readiness failure.

The [direct validation](research/r5-janus-live.md) used the following **lab
harness** permissions, separate from the local collector and normal adapter.

| Identity | Access used | Why |
|---|---|---|
| Operator | Core `nodes` **list** across the cluster | Resolve current UIDs, check membership before and after each capture. |
| Operator | Core `pods` **create**, **get**, **list**, **watch**, **delete** in the test namespace | Server dry-run, create the temporary pod, wait for readiness, check the assigned node and UID, remove and verify cleanup. |
| Operator | `pods/exec` **create** (client-dependent **get**) in the test namespace | Stream the binary into ephemeral storage, verify its digest and run the local command. A collector image with a fixed entrypoint could use `pods/log` **get** instead. |
| Pod | No Kubernetes API token or API verbs | NVIDIA management device visibility via the installed runtime; non-root process reads local sysfs. Visibility of all GPUs is sensitive even without requesting a schedulable GPU. |
| Admission | Existing policy permitting the runtime and requested security context | `hostNetwork: false` was sufficient for PCI, NVLink and rates. Only host netdevice aliases needed `hostNetwork: true`, which triggers a Pod Security baseline warning. |

The observed SCCs were `openshift-ai-llminferenceservice-multi-node-scc`
for isolated networking and `benchflow-hostpath-runtime` for host networking.
These are observed selections, **not** required grants or proof that a
restricted service account can run this pod. No new permissions were granted.

### Earlier diagnostic capture

The [capture and replay](research/r5-janus-replay.md)
used existing operator pods. The operator needed core `nodes` **list**, core
`pods` **list** and **get**, and `pods/exec` **create** in `nvidia-gpu-operator`
and `nvidia-network-operator` (some clients also use **get** on `pods/exec`).
Exec is powerful even for read-only commands. Do not grant it to the adapter,
browser or dashboard users. No operator pod, cluster role or SCC was created
or changed. A future collector workload requires separate review of its
service account, device mounts, namespace visibility and SCC.

## Other components and boundaries

| Component | Access boundary |
|---|---|
| ConfigIQ sizing / AISimulators | No cluster credentials. Operates on model, workload and simulator inputs. |
| Existing ConfigIQ dashboard plugin | Signed-in caller via `/api/k8s`: API discovery, **list** `projects.project.openshift.io`, **create** `selfsubjectaccessreviews.authorization.k8s.io`, **create** `llminferenceservices.serving.kserve.io` for strict dry-run and actual creation, **get** for status in the target project. [Source](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/plugin/src/operations.ts). Listing originated deployments would additionally require **list** in that project. |
| KServe / LeaderWorkerSet controllers | Existing controller identities reconcile child resources. Users do not need controller privileges to submit an LLMInferenceService. |
| Future inventory publisher | Separate administrator-managed writer. Publication could require targeted Node label patches and ConfigMap writes. No such grants are part of the current reader. |
| Future DRA or SR-IOV enrichment | Plan separate opt-in reads for ResourceSlices, DeviceClasses, project claims and relevant operator resources. Not required for current discovery. |
| Active RHAII validation | Different operation: existing controller provisions resources and Jobs, including privileged workloads. See [R5](research/r5-passive-inventory.md). Do not substitute it for passive inventory. |
| SBR installation | Separate [administrator operation](https://github.com/thameem-abbas/toolbox/tree/main/openshift/networking/sbr) involving a temporary privileged DaemonSet and host CNI directory writes. Not part of NAD discovery or model review. |

When adding a reader or check, document the identity, API group, resource,
verb, scope, local privileges and behavior on denial here before widening access.
