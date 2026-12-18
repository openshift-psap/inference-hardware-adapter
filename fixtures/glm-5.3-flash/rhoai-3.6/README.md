# GLM-5.3-Flash · single-node TP8 reference

Offline fixture from [Inference Playbooks at `677ce00d`](https://github.com/openshift-psap/inference-playbooks/tree/677ce00d885a91274141c282f105746bf07acbb3/models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k). Files retain their upstream paths relative to this directory and the [MIT notice](LICENSE.playbooks). No model weights or credentials are included.

| Input | What to verify |
|---|---|
| [Recipe](models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/recipe.yaml) | `glm-5.3-flash-h200-x8-mtp3`, single-node, TP8, FP8, GuideLLM 8k/1k, latency objective. |
| [Hardware profile](hardware-profiles/nvidia-h200-sxm-8x-nvlink-r1.yaml) | Revision 1, eight H200 SXM GPUs, NVLink, no network requirement. The 141 GiB field is nominal metadata. |
| [RHOAI override](models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/platforms/rhoai-3.6.yaml) | Empty upstream override. |
| [Reference manifest](models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml) | One replica, no worker or prefill pool. Requests and limits: 8 dedicated GPUs, 32 CPUs, 384 GiB. Preserve the source's MTP3 and parser arguments. |

Reference manifest SHA-256: `1db8eb0b3910b2aa8cb1d9d87162d1a679e45adb8e8b0390b910f2e463ddfffd`.

The profile's 512 GiB host minimum and the recipe's 384 GiB pod request describe different things. Do not rewrite one to match the other. The source manifest uses a project PVC and a Secret reference and omits an explicit image. Before any live use verify the checkpoint revision, site references and resolved runtime. No live deployment is implied.

## Expected review cases

These are synthetic inputs to [the matching rules](../../../docs/hardware-inventory-contract.md#recipe-fit-and-nvlink-domains), not observed results. Assume all other requirements and site bindings are satisfied.

| Candidate | Expected result |
|---|---|
| One full eight-GPU NVLink domain, tested workload and sufficient SLO | `compatible`. No RDMA request, NAD, second node or network profile required. |
| Same candidate with spare matching nodes and unused NICs | Same result. Use one node. |
| Two nodes of four H200s each | `incompatible` for this single-node TP8 recipe. Offer independent sizing. |
| One eight-GPU node, two four-GPU NVLink domains and no split-specific record | `unsupported` with a visible warning. Do not emit TP8. Evaluate two TP4 replicas in ConfigIQ only if the model fits each replica. |
| Same split with performance evidence explicitly covering the recipe, workload and split | Review the tested layout; do not infer full connectivity. |
| NVLink present but domain membership unknown | `indeterminate`, not a count-based match. |
| Hardware fits, but workload untested or SLO unmet | Offer ConfigIQ with model and intent. Do not change recipe arguments or treat benchmark values as targets. |

The [GuideLLM](https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/results/forge-622c071b5bc24679beb6a47b43b4a0ad-guidellm/run.yaml) and [AIPerf](https://github.com/openshift-psap/inference-playbooks/blob/677ce00d885a91274141c282f105746bf07acbb3/models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/results/forge-622c071b5bc24679beb6a47b43b4a0ad-aiperf/run.yaml) records remain upstream. Both cite the same hardware profile; that citation alone is not evidence for a 4+4 split.
