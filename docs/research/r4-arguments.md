# R4 · Kimi-K3 argument ownership on RHOAI 3.6

**Finding: the two outputs are not interchangeable.** Quick deploy preserves the pinned Playbooks artifact. ConfigIQ's upstream `llminferenceservice` target rejects PP2 before rendering arguments. Even identical scheduler limits would not produce the Playbooks worker. Keep combined deployment blocked; the rules below are proposals for reviewing a future supported combination.

## What the sources establish

- **Playbooks `71f55b0`**: the [contributed recipe](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/recipe.yaml) marks **all 14 shared flags and the worker port required**, including tuning values. That establishes recipe fidelity, not universal Kimi startup requirements. The [3.6 override](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/platforms/rhoai-3.6.yaml) selects digest-pinned RHAII vLLM 0.31.0, not generic 0.29.0. Compare the rendered [leader](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml#L5-L46) and [worker](https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml#L72-L102): both use `VLLM_ADDITIONAL_ARGS`; only the worker appends `--port 8000`. Model URI/revision, served name and TP8 × PP2 are structured fields.
- **ConfigIQ `f038af1`**: [request `include=engine`](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/README.md#L241-L273) and inspect the selected recommendation's `configs[i].engine` or Pareto row's `engine`. AISim [recompiles the saved candidate](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/app.py#L5226-L5245) and [extracts role limits](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/app.py#L5057-L5145). A missing section gives no deployable evidence. The [recommendation test](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tests/unit/tools/test_api_service.py#L6061-L6083) demonstrates aggregate TP2; the separate [renderer fixture](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tests/unit/tools/test_deploy_llmisvc.py#L35-L97) supplies Qwen TP1 × PP1. Neither is a Kimi-K3 evaluation. No matching evaluated Kimi row was available for this comparison.
- **Target boundary**: [aggregate maps to `spec.template`; disaggregated adds `spec.prefill`](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/catalog.py#L244-L262). Prefill/decode are not pipeline leader/worker. [Topology checks](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/llmisvc.py#L136-L167) require PP=DP=1. The [builder](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/llmisvc.py#L355-L430) requires a model URI, defaults the served name to the engine model, rejects explicit router policy and leaves the image to the platform unless a caller acknowledges an unverified override. That acknowledgement does not prove runtime parity.

## Proposed review by argument

Apply only **after** independent sizing and explicit selection of a deployment artifact. The [intent handoff](../distributed-inference-inventory.md) carries model and use case only. ConfigIQ elicits targets separately; neither recipe benchmark numbers nor flags, hardware, topology, site settings or credentials seed the recommendation.

The comparison column uses the linked renderer fixture to illustrate the [target's typed flag mapping](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/llmisvc.py#L68-L117). “Absent” means no dedicated flag from the evaluated role, not that the feature is disabled.

| Required Playbooks argument | ConfigIQ comparison | Proposed owner and conflict rule |
|---|---|---|
| `--trust-remote-code` | Absent | Model owner and site policy: require approval for the pinned revision; denial blocks this recipe. |
| `--attention-backend FLASHMLA` | Absent | Runtime owner: verify image and accelerator support; block substitution without renewed validation. |
| `--moe-backend humming` | Absent | Runtime owner: verify checkpoint/kernel pairing; MoE widths do not select this backend. |
| `--gpu-memory-utilization 0.90` | `0.9` equal | Evaluated memory budget: compare numerically; a change requires a new fit assessment. |
| `--max-num-seqs 256` | `256` equal | ConfigIQ scheduler limit: check source; capacity sizing can report `requested`, not evaluated concurrency. |
| `--max-model-len 131072` | `40960` differs | ConfigIQ context limit: confirm prompt plus output requirement; never silently shrink or enlarge. |
| `--max-num-batched-tokens 4096` | `8192` differs | ConfigIQ iteration budget: review with chunked prefill and sequence limit, not as input length. |
| `--disable-custom-all-reduce` | Absent | Distributed runtime owner: retain unless collective behavior is revalidated. |
| `--no-enable-flashinfer-autotune` | Absent | Runtime owner: preserve the negative polarity; omission is not equivalent without default evidence. |
| `--distributed-timeout-seconds 10800` | Absent | Target owner: review NCCL initialization separately from probe timeout. |
| `--cpu-distributed-timeout-seconds 10800` | Absent | Target owner: review Gloo/model-loading timeout independently. |
| `--enable-auto-tool-choice` | Absent | Serving API owner: review jointly with the tool parser. |
| `--tool-call-parser kimi_k3` | Absent | Model owner: require matching tool-call behavior; do not infer from model ID. |
| `--reasoning-parser kimi_k3` | Absent | Model owner: verify reasoning output independently of tool support. |
| `--port 8000` | No worker | Target renderer: worker only; reject copying to the leader or treating decode as worker. |

**ConfigIQ-only explicit settings in the fixture:** `--block-size 16`, `--enable-prefix-caching`, `--no-enable-chunked-prefill`, `--kv-cache-dtype auto`. Playbooks leaves these unstated. ConfigIQ owns evaluated cache geometry, dtype and scheduler behavior; verify each against the pinned runtime before accepting equivalence. `--quantization` is omitted in the fixture (`not-modeled`); recipe metadata `MXFP4` is not a CLI instruction. Require model/runtime confirmation of any explicit quantization mapping. Keep `VLLM_USE_RUST_FRONTEND=0`, `VLLM_USE_V2_MODEL_RUNNER=1` and NCCL environment choices in the platform review, not the sizing inputs.

## Proposed conflict handling

1. **Check identity and representability first.** Compare checkpoint, served name, runtime digest/version, role layout and structured parallelism. Refuse mismatches, unsupported roles or absent evaluated evidence for a combined claim. Never encode PP2 through extra flags or two replicas.
2. **Compare effective values per role.** Record source, original spelling, proposed value, owner and disposition. `evaluated` must survive exactly in meaning; `requested` needs explicit review and carries no evaluation claim. The [renderer](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/llmisvc.py#L182-L238) emits stated values, including explicit booleans; null `backend-default` and `not-modeled` are omitted. Only the former delegates to a default; neither proves agreement with a required flag. Verify defaults against the actual image and launch template.
3. **Reject ambiguity.** Normalize [hyphens, underscores, `=`, and negation](https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/engine.py#L129-L140) while retaining polarity. Reject duplicate settings, short aliases, conflicting structured fields, unreviewed extras and a second `VLLM_ADDITIONAL_ARGS`. Equal sources justify one emission, never concatenation.
4. **No precedence on disagreement.** A changed required value means a separate customized variant. Keep quick deploy intact or obtain owner review of that variant; rerun sizing if evaluated assumptions change. For unmodeled additions require runtime validation and disclose prediction limits. Review both final role diffs before accepting any combined result.

## Open decisions

- Which required flags may Playbooks maintainers relax for a named variant, and what runtime/API evidence qualifies each exception?
- Who supplies a revision-matched Kimi-K3 recommendation with per-field provenance and verifies effective defaults on the RHAII digest?
- Which upstream renderer will own PP2 worker placement and worker-only arguments, and what role-by-role evidence will establish parity before enabling that path?
