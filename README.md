# Inference hardware adapter

**[Architecture and progress map](docs/architecture-map.md)** · [Discovery flow](docs/architecture-map.md#2-hardware-discovery) · [What’s left](docs/architecture-map.md#5-roadmap)

**Python library, CLI and local review API.** The adapter checks a pinned [Inference Playbooks](https://github.com/openshift-psap/inference-playbooks) manifest against a site binding. It works offline by default, with [optional read-only Kubernetes discovery](docs/inventory.md). The Kimi-K3 example reproduces the [manually deployed Janus reference](docs/research/phase-0-janus.md).

## Container image

The [adapter image workflow](.github/workflows/adapter-image.yml) tests the
CLI and chart, then publishes Linux amd64 images to
`ghcr.io/thameem-abbas/inference-hardware-adapter`. Use the immutable
`refresh.image` reference from the successful Actions run in the
[Helm chart](deploy/README.md). See [publishing](docs/publishing.md)
for tag rules and package visibility.

For passive hardware discovery, `adapter discover --collect-image fork`
selects the [digest-pinned RHAII fork image](docs/publishing.md#passive-collector).
See [packaged collection](docs/discovery.md#packaged-collection) for required options.

## Try it locally

From the repository root with [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
KIMI=fixtures/kimi-k3/rhoai-3.6
uv run adapter check "$KIMI/reference.yaml" --profile "$KIMI/site.yaml"
uv run adapter render "$KIMI/reference.yaml" --profile "$KIMI/site.yaml"
uv run adapter render "$KIMI/reference.yaml" --profile "$KIMI/site.yaml" --format yaml
uv run pytest -q
```

`check` prints the class decision. `render` returns JSON with reasons, input digests and, on success, the exact object, its canonical SHA-256 and a field-level diff. `--format yaml` prints only a successful manifest on stdout; reasons go to stderr. There is no deploy command. See [CLI inputs, limits and examples](docs/offline-cli.md).

To inspect the cluster before choosing a recipe, run [hardware class discovery](docs/classes.md):

```sh
uv run adapter classes discover --kubeconfig "$KUBECONFIG"
```

The [class review API](docs/classes.md#class-review-api) exposes the same report
through Python and `GET /v1/classes` for a future administrator UI. Use
[class approval and revocation](docs/classes.md#local-hardware-approval)
to record a local hardware decision independently of recipe bindings.

[Screen a Playbooks catalog](docs/classes.md#catalog-wide-matching) against
currently approved classes with `adapter classes match --catalog PATH` using
the same kubeconfig and snapshot arguments as discovery.

For multiple operators, [install the Helm chart](deploy/README.md) and use
[staged ConfigMap publication](docs/shared-inventory.md).
Edit `iha-staged`, review changes, then apply the reviewed revision. Refresh
preserves drafts and rechecks only previously applied bindings.

For a specific recipe, use [read-only profile discovery](docs/discovery.md) or opt into [packaged RHAII collection](docs/discovery.md#packaged-collection):

```sh
uv run adapter discover "$PLAYBOOKS/.build/site/catalog.json" \
  --recipe glm-5.3-flash-h200-x8-mtp3 --project chat \
  --kubeconfig "$KUBECONFIG" > candidate.yaml
```

Inspect a generated candidate or an existing site file before approving its revision:

```sh
profile=candidate.yaml
# Read-only: inspect candidates and the revision for administrator review.
uv run adapter inventory --kubeconfig "$KUBECONFIG" --profile "$profile"
# Review and save the exact revision locally, then reload the dashboard.
uv run adapter approve --kubeconfig "$KUBECONFIG" --profile "$profile"
```

## Planned dashboard experience

The ConfigIQ plugin will host **Recipes** in its left navigation, with
Inference Playbooks as the recipe source. See the [first-stage plan](docs/first-stage.md).

- **Quick deploy:** preserve a compatible recipe and adapt only site-specific settings.
- **Size with ConfigIQ:** go straight to sizing when no suitable recipe exists or the user wants to customize. Pass the model and user intent; ask for service-level objectives in ConfigIQ.

Both paths lead to the same manifest review. RHOAI manages the running deployment. The choice depends on recipe fit, not cluster size.

## Design documents

| Document | Review focus |
|---|---|
| [Permissions by component](docs/permissions.md) | Kubernetes verbs, local device access, privileged diagnostics and deployment boundaries |
| [Offline GPU–NIC locality](docs/inventory.md#offline-gpu-to-port-locality) | Compare all observed GPU–port paths, NUMA distances and visible PCI bridges |
| [Architecture and phases 0–5](docs/distributed-inference-inventory.md) | Provider boundaries, hardware discovery and deployment decisions |
| [Inventory contract and label matrix](docs/hardware-inventory-contract.md) | Node classes, selectors, administration and proposed deployment profiles |
| [Draft JSON Schema](docs/hardware-inventory-v1alpha1.schema.json) | `NodeTypeCatalog` and `HardwareInventory` only |
| [Phase 0: Kimi-K3](docs/phase-0-multi-node-manifests.md) | RHOAI 3.6, two eight-GPU H200 nodes, TP8 × PP2 |
| [Reference and adapted manifests](fixtures/kimi-k3/rhoai-3.6/README.md) | Manual Janus candidate, reviewed differences and strict dry-run result |
| [Single-node GLM-5.3-Flash fixture](fixtures/glm-5.3-flash/rhoai-3.6/README.md) | TP8 × one replica, no RDMA, full versus split NVLink domains |
| [Working notes and research status](docs/research/README.md) | Live evidence, persistent attachments, pending decisions and next checks |

## Initial validation and ownership

Phase 0 passed with a manually adapted manifest. The project is ready for [transfer review](docs/transfer-review.md) with `openshift-psap`. Phase 1 and upstream acceptance of RHAII changes are not transfer prerequisites.

- [x] Review the pinned Kimi-K3 manifest diff, then demonstrate [live inference on Janus](docs/phase-0-multi-node-manifests.md#phase-0-exit-criteria) with whole-node GPU pods and shared RDMA.
- [ ] Demonstrate a compatible profile, a missing network binding and a customization request. Confirm that a shared RDMA resource count alone cannot establish equivalence to composite GPU–NIC pairs.
- [ ] Review the catalog and site-binding boundary with both consumer projects. Record known limitations and the tested revisions.
- [ ] Confirm receiving maintainers and public visibility with `openshift-psap`.

Transfer the repository with its history after validation and acceptance. Update ownership references, remotes and consumer links at that time. See the [first-release scope](docs/distributed-inference-inventory.md#first-release-scope) for the separate product qualification criteria.

## License

Licensed under the [Apache License, Version 2.0](LICENSE) (`Apache-2.0`). The Playbooks fixtures retain their [upstream MIT notice](fixtures/kimi-k3/rhoai-3.6/LICENSE.playbooks).
