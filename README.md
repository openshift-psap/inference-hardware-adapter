# Inference hardware adapter

**Design proposal · [Phase 0 live Kimi-K3 inference passed on Janus](docs/research/phase-0-janus.md).** The adapter connects [Inference Playbooks](https://github.com/openshift-psap/inference-playbooks) and [ConfigIQ](https://github.com/redhat-performance/configiq) to the same cluster hardware inventory and deployment settings.

- **Quick deploy:** preserve a compatible recipe and adapt only site-specific settings.
- **Size with ConfigIQ:** go straight to sizing when no suitable recipe exists or the user wants to customize. Pass the model and user intent; ask for service-level objectives in ConfigIQ.

Both paths lead to the same manifest review. RHOAI manages the running deployment. The choice depends on recipe fit, not cluster size.

## Design documents

| Document | Review focus |
|---|---|
| [Architecture and phases 0–5](docs/distributed-inference-inventory.md) | Provider boundaries, hardware discovery and deployment decisions |
| [Inventory contract and label matrix](docs/hardware-inventory-contract.md) | Node classes, selectors, administration and proposed deployment profiles |
| [Draft JSON Schema](docs/hardware-inventory-v1alpha1.schema.json) | `NodeTypeCatalog` and `HardwareInventory` only |
| [Phase 0: Kimi-K3](docs/phase-0-multi-node-manifests.md) | RHOAI 3.6, two eight-GPU H200 nodes, TP8 × PP2 |
| [Reference and adapted manifests](fixtures/kimi-k3/rhoai-3.6/README.md) | Manual Janus candidate, reviewed differences and strict dry-run result |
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
