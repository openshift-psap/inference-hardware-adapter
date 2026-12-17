# Inference hardware adapter

**Design proposal · initial validation pending.** The adapter connects [Inference Playbooks](https://github.com/openshift-psap/inference-playbooks) and [ConfigIQ](https://github.com/redhat-performance/configiq) to the same cluster hardware inventory and deployment settings.

- **Quick deploy:** preserve a compatible recipe and adapt only site-specific settings.
- **Customize with ConfigIQ:** carry the recipe context into sizing when the user wants different performance, hardware or workload settings.

Both paths lead to the same manifest review. RHOAI manages the running deployment. The choice depends on recipe fit, not cluster size.

## Design documents

| Document | Review focus |
|---|---|
| [Architecture and phases 0–5](docs/distributed-inference-inventory.md) | Provider boundaries, hardware discovery and deployment decisions |
| [Inventory contract and label matrix](docs/hardware-inventory-contract.md) | Node classes, selectors, administration and proposed deployment profiles |
| [Draft JSON Schema](docs/hardware-inventory-v1alpha1.schema.json) | `NodeTypeCatalog` and `HardwareInventory` only |
| [Phase 0: Kimi-K3](docs/phase-0-multi-node-manifests.md) | RHOAI 3.6, two eight-GPU H200 nodes, TP8 × PP2 |

## Initial validation and ownership

Incubate under `thameem-abbas`. The proposed transfer target is `openshift-psap/inference-hardware-adapter`. Record the following evidence before requesting transfer:

- [ ] Reproduce the pinned Kimi-K3 reference offline. Review the manifest diff for both roles, preserving the checkpoint, runtime, parallelism and resource requirements.
- [ ] Demonstrate a compatible profile, a missing network binding and a customization request. Confirm that a shared RDMA resource count alone cannot establish equivalence to composite GPU–NIC pairs.
- [ ] Review the catalog and site-binding boundary with both consumer projects. Record known limitations and the tested revisions.
- [ ] Confirm receiving maintainers and repository visibility with `openshift-psap`.

These are proposed acceptance criteria, not completed checks. Transfer the repository with its history after validation and acceptance. Update ownership references, remotes and consumer links at that time.

## License

Licensed under the [Apache License, Version 2.0](LICENSE) (`Apache-2.0`).
