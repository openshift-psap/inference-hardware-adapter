# Kimi-K3 · Phase 0 review fixtures

**17 December 2026: strict server dry-run and [live inference](../../../docs/research/phase-0-janus.md) passed on Janus.** These are manual review fixtures, not output from an implemented adapter. The create dry-run below requires an unused object name.

| Artifact | SHA-256 |
|---|---|
| [Reference](reference.yaml) · exact [Inference Playbooks platform manifest](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml) | `ca1c4d32c24f5dd034981d0533c51af0df6d02c4e7bbee9ada60e14f840b8861` |
| [Janus candidate](janus-shared-rdma.yaml) · whole-node GPU and shared RDMA | `7a649a85c5f0a164cfc8840de1608d89540ca48b32661b108d87282c58f0230e` |
| [Static site binding](site.yaml) · adapter input for offline replay | `e4e64c29e4f6f7e3bf53ee4263630b12a930b96394d2048005a2fb6ec1ca8fbf` |

## Review the changes

The reference and its adapted copy retain the [Playbooks MIT notice](LICENSE.playbooks).

Run from this directory with the intended Janus kubeconfig selected:

```sh
diff -u reference.yaml janus-shared-rdma.yaml
oc -n kimi-k3 create --dry-run=server --validate=strict -f janus-shared-rdma.yaml -o yaml
```

The diff should show only:

1. Project `kimi-k3` and one Multus annotation selecting `dhcp-host-device-port-1` through `-8` as `rail0` through `rail7`. The [NADs](../../../docs/research/r1-multus.md) supply DHCP and SBR, not resource injection.
2. The same H200 instance selector on `spec.template` and `spec.worker`.
3. Replacement of `composite.dra.io/gpu-nic-pair: 8` in both requests and limits of both `main` containers with eight dedicated GPUs and one shared RDMA unit each. One share is specific to this deployment, not an SR-IOV request.

Reversing these edits reproduced the original parsed YAML exactly. In particular, one replica still spans two TP8 stages, with the pinned checkpoint, image, router and role-specific arguments intact. The Janus API returned an identical `spec` and Multus annotation. No service, LeaderWorkerSet or pod remained in the namespace after the check.

## Live gate

Admission of the parent object does not exercise child controller reconciliation. Before deploying, confirm exclusive use of the 16 GPUs and 16 host interfaces, the [host restoration caveat](../../../docs/research/r1-multus.md), checkpoint readability, and the repeated worker `--port 8000` from the [installed PP preset and recipe](../../../docs/research/r2-kserve.md). Verify actual network annotations, resources, ranks and transport on both pods, then readiness and inference. See the [acceptance criteria](../../../docs/phase-0-multi-node-manifests.md#phase-0-exit-criteria).
