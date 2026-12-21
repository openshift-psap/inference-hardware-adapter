# Inference hardware adapter Helm chart

Install one release per dedicated OpenShift namespace. The adapter CLI
remains usable from an operator workstation. No resident API, controller,
GPU allocation or RHAII installation is required by this chart.

## Versioning

| Version | Meaning |
|---|---|
| Chart `0.1.0-alpha.5` | Helm SemVer. Bump for any change to templates, packaged manifests, defaults or the values contract. Never replace an existing release artifact. |
| App `0.1.0a5` | Python project version from `pyproject.toml`. This is metadata, not the image pull reference. |
| Image digest | Pin each executable independently. Rebuilds and mirror changes are explicit values, not mutable tags. |
| `hardware.inference.openshift.io/v1alpha1` | Stored document schema. A chart upgrade does not migrate documents. Check reader compatibility before upgrading or rolling back. |

Package from the repository root. Keep your site values and private files
**outside** the chart directory. Helm retains values in release history.

```sh
helm lint --strict deploy
helm package deploy --destination dist
CHART=dist/inference-hardware-adapter-0.1.0-alpha.5.tgz
helm show chart "$CHART"
```

## First install

Use the local archive until a chart registry is published. The defaults
install three named inventory Roles with no end-user bindings. For example,
put your real users, groups or service accounts in a separate `site.yaml`:

```yaml
subjects:
  editors:
    - kind: Group
      name: hardware-editors
      apiGroup: rbac.authorization.k8s.io
  publishers:
    - kind: Group
      name: hardware-publishers
      apiGroup: rbac.authorization.k8s.io
  consumers:
    - kind: ServiceAccount
      name: configiq
      namespace: dashboard
```

```sh
NS=inference-hardware
helm upgrade --install iha "$CHART" --namespace "$NS" --create-namespace \
  -f site.yaml --wait --timeout 5m
oc -n "$NS" get configmap iha-inventory iha-staged iha-catalog
```

The one-time post-install hook uses `oc` to create missing documents only.
It has no update, patch or delete permission. Existing documents, including
comments and pending changes, are never imported into Helm. The hook uses
OpenShift's assigned non-root UID. Mirror `bootstrap.image` by digest when
needed. For a hookless installation, precreate `shared/configmaps.yaml`
once and set `bootstrap.enabled: false`. Do not install both raw Roles and
Helm Roles in one namespace; existing unmanaged Roles need a separate migration.

The publisher still needs the separate cluster discovery and project reads
described in the repository's `docs/permissions.md`. Import initial snapshots
with `adapter shared refresh --snapshot ...`, edit `iha-staged`, then use
`adapter shared review` and `adapter shared apply --revision ...`.
Helm never approves a binding. Keep collector launcher access in a separate
namespace; the collector can see sensitive device details.

## Optional on-demand refresh

Build the adapter image with `podman build -f Containerfile -t <local-tag> .`
from the repository root, publish to an accessible registry and record the
registry digest. Add this to `site.yaml`, replacing the placeholder:

```yaml
refresh:
  enabled: true
  image: registry.example.org/inference/hardware-adapter@sha256:<64-hex-digits>
  nadProjects: [inference]
```

Re-run the Helm upgrade command. The chart installs a suspended CronJob,
service account, read permissions for inventory providers and NAD lists
in the named existing projects, and update access to the two generated
ConfigMaps. Include **every** referenced NAD project; a missing grant can
withhold a binding. An auxiliary ConfigMap holds a client configuration
pointing to the projected service account token file, never a token value.

```sh
job=iha-refresh-$(date +%s)
oc -n "$NS" create job "$job" --from=cronjob/iha-refresh
oc -n "$NS" logs -f "job/$job"
```

Serialize manual jobs and other publishers. `shared refresh` reuses stored
snapshots and rechecks Kubernetes evidence; it does not launch collectors,
test traffic, edit `iha-staged` or apply pending approvals. Recapture hardware
separately after device or driver changes.

## Upgrade and rollback

```sh
helm history iha -n "$NS"
helm upgrade iha "$NEXT_CHART" -n "$NS" -f site.yaml --wait
helm rollback iha "$PREVIOUS_RELEASE_REVISION" -n "$NS" --wait
```

The rollback argument is the numeric Helm release revision, not a chart
version or inventory digest. Recheck the catalog and review after a change.
Alpha 4 adds project-specific `shared render` and the optional driver-managed
`compositeRoce` binding. Upgrading does not change the selected strategy.
Before downgrading to alpha 3, replace or withdraw any composite bindings
using alpha 4 review and apply, then verify both staged and applied documents.
Alpha 3 supports optional `infrastructure.provider` in staged bindings.
Upgrade the CLI, refresh image and strict catalog readers before opting in.
Before rolling back to alpha 2, remove that metadata from staging and
review and apply the change with alpha 3 so older readers can load the documents.
Helm rollback changes packaged resources, not hardware approvals. To roll
back a binding, stage the earlier settings and review against current facts.
`helm uninstall iha -n "$NS"` retains the three live ConfigMaps; protect
their namespace and back them up separately. Deleting that namespace would
also delete its state.
