# Offline manifest review

Use Python 3.11+ and `uv sync --locked`, or install the project with `python -m pip install .`. These examples use local files only. [Cluster reads](inventory.md) require an explicit `--kubeconfig`. Neither mode runs admission or deploys.

## Single-node example

```sh
GLM=fixtures/glm-5.3-flash/rhoai-3.6
SOURCE="$GLM/models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml"
uv run adapter check "$SOURCE" --profile "$GLM/site.yaml"
uv run adapter render "$SOURCE" --profile "$GLM/site.yaml" --format yaml
```

The [GLM binding](../fixtures/glm-5.3-flash/rhoai-3.6/site.yaml) selects one full eight-GPU domain from a four-node example pool. Only the namespace and selector change. A split `[4, 4]` returns `unsupported` without a manifest. Evaluating two TP4 replicas belongs to a separate ConfigIQ sizing request; this tool never rewrites serving arguments.

## Static inputs and trust boundary

`StaticBinding` is a local, pre-resolved fixture format, not a Kubernetes object or an implementation of the full [R8 publication API](research/r8-api-contracts.md). Supply a trusted administrator-reviewed binding and a reviewed, portable, credential-free Playbooks manifest. The source SHA-256 pins exact bytes, including line endings. This detects drift, not authorship: do not treat a binding supplied alongside an untrusted manifest as approval. Output contains the original workload fields, including secret **references**; do not supply embedded credentials.

- `source` records recipe identity, Git commit, digest, original device key, accelerator requirements and transport. `site` supplies one homogeneous class, a project, nonempty selector, dedicated whole GPU count, known NVLink domain sizes and per-node allocatable CPU (millicores) and memory (bytes). These are assertions, not verified observations or free capacity.
- One `serving.kserve.io/v1alpha2` `LLMInferenceService`, one replica, one `main` container per role. Supported shapes are single-node TP without secondary networking and uniform two-node TP × PP2 with RoCE. CPU and memory requests are read from both roles. Preserve the checkpoint, image, flags, limits, router and probes. Existing claim or Multus writers and unsupported shapes are refused.
- The [Kimi binding](../fixtures/kimi-k3/rhoai-3.6/site.yaml) is a hand-qualified replay, not evidence of automated class eligibility. `manualReplay: true` permits the legacy recipe's unknown reference speed **with a warning**. New multi-node requirements need `referenceMbps` per port. Four faster links cannot replace eight required links.
- Map each participating port to a distinct slot, NAD and pod interface. Shared mode requires exclusive host-device access, a resource key, explicit units per pod and per-node supply. SR-IOV mode supports one VF per distinct `vfResource` pool per port, with manifest-owned requests. Actual port coverage, exclusive availability, admission behavior and NAD contents require independent verification. Aggregate VF pools, claim generation, IB and heterogeneous roles are outside this preview.

For a refusal example, copy `site.yaml` to a temporary location and remove a port's `nad` value. `render` reports `missing_binding` and omits the manifest, digest and diff. Authorizing a revision, verifying a site and submitting as a caller remain separate responsibilities.

## Results

| Exit | Meaning |
|---|---|
| `0` | `compatible` or `compatible_with_warnings`; review all reasons |
| `1` | `unsupported`, `incompatible` or `indeterminate`; no artifact |
| `2` | Bad invocation, unreadable input or invalid document |

JSON review results use `hardware.inference.openshift.io/v1alpha1`. `inputs.artifact` is the raw file digest; `inputs.profile` and `manifestDigest` hash RFC 8785 canonical JSON. `evaluatedRevision` also includes the offline policy version. Diffs use escaped JSON Pointer paths and `before`/`after` values. The CLI does not mint the full catalog or publication pins needed for an online review.

```python
from pathlib import Path
from inference_hardware_adapter import adapt, load_yaml

root = Path("fixtures/kimi-k3/rhoai-3.6")
binding = load_yaml((root / "site.yaml").read_bytes())
review = adapt((root / "reference.yaml").read_bytes(), binding)
print(review["compatibility"]["decision"])
```

## Playbooks dashboard preview

Point `PLAYBOOKS` at the Playbooks checkout containing the local plugin harness.
Build the catalog there using `tools/build-site.py` first. From the adapter root:

```sh
uv run --locked adapter preview "$PLAYBOOKS/.build/site/catalog.json" \
  --profile fixtures/kimi-k3/rhoai-3.6/site.yaml \
  --profile fixtures/glm-5.3-flash/rhoai-3.6/site.yaml \
  > "$PLAYBOOKS/.build/adapter-reviews.json"
"$PLAYBOOKS/.build/venv/bin/python" "$PLAYBOOKS/plugin/build_preview.py" \
  --reviews "$PLAYBOOKS/.build/adapter-reviews.json"
```

`preview` is a build-time bridge for these RHOAI 3.6 examples, not a live
inventory API. It checks the selected entry's manifest bytes and canonical
Playbooks hardware profile hash against `artifactDigest` and `hardwareDigest`,
then checks accelerator and network facts against the binding. A later
Playbooks checkout can reuse an unchanged artifact and profile. Missing,
duplicate, blocked or stale entries stop the build. A valid entry with an
incompatible class instead returns its reasons without a manifest.

The preview JSON contains the class selectors, review objects and local
revision pins, not the private site inputs. Keep it local. A successful
preview build does not authorize submission. The original Kimi profile lacks
a reference speed; the adapter identifies that source explicitly rather than
reporting the known target speed as missing.
