# R4 · Resolving serving arguments at manifest review

**Choose one deployment source. Compare against the other only as evidence.** Quick Deploy preserves a compatible platform recipe. Customization starts with model identity and explicit user intent; ConfigIQ collects SLOs and sizes independently. A recipe is neither a prerequisite nor a bag of defaults. The common review checks what each process would actually launch.

**Scope decision:** The [adapter workflow](../distributed-inference-inventory.md#serving-configuration-ownership) requires no cross-source reconciliation. The procedure below is background for a future explicit equivalence study, not a Quick Deploy or customization gate. How ConfigIQ sources model-specific functional arguments is deferred.

The traces extend the [Kimi argument inventory](r4-arguments.md). Neither has a matching evaluated ConfigIQ row in the evidence reviewed. Kimi fails the ConfigIQ target topology check. GLM‑5.3‑Flash has a catalog and TP8 shape overlap, but fails stronger equivalence checks.

## Decision procedure

1. **Freeze the baseline.** For Quick Deploy record recipe commit, platform override, rendered manifest and prerequisites. Allow only reviewed site bindings (namespace/name, placement, equivalent resource/network binding and access to identical weights). Diff against that manifest. A request to change a serving setting starts customization; never turn an incompatible recipe into a smaller Quick Deploy.
2. **For customization, select a result, not a recipe.** Do not forward recipe flags, benchmark values, hardware, topology or site data as sizing inputs. In ConfigIQ confirm workload, prompt plus generation budget, latency/throughput goals and supported constraints. Record simulator/build, system, workload, objective, result ID or response digest and selected `configs[i].engine` or `candidates[i].engine` with `include=engine`. Keep the original [field sources][contract]. Missing/null engine, unavailable result or an unidentifiable row stops deployment. Rerun to obtain evidence; never reconstruct a row from request defaults, a nearby candidate or a fixture.
3. **Check the selected target before comparing flags.** Match model and actual weights, tokenizer, quantization, backend, accelerator and role layout to the selected result. Verify URI contents independently of the served alias. For [ConfigIQ’s v1alpha2 target][target] require a model URI, supported backend, no explicit router policy, positive replicas and TP, PP=DP=1, CP/DCP absent or 1, expert TP absent or equal to TP and EP absent or 1 [per role][topology]. Aggregate uses `spec.template`; decode uses it with a separate prefill pool. A mismatch with an *optional reference recipe* rules out equivalence, not an independently valid custom deployment. A mismatch with the selected result or mandatory user constraint blocks that deployment.
4. **Expand and compare per role.** Record structured fields, image digest, resolved preset and revision, merged command, positional arguments, environment, model config and conditional branches. Trace through shell quoting to ordered argv, then through the exact engine’s parser and model/hardware-dependent defaults. Keep unknowns explicit. Compare the union of keys, including settings not in the typed engine section. Use one review row per role and setting: `source path + raw tokens → typed value/source → effective value + evidence → owner → disposition/reason`. Compare before and after site binding; invalidate review on a changed input, preset, image or row.
5. **Return a decision.** *Pass* means eligible for the shared manifest diff and confirmation. *Review* holds submission pending named evidence or an explicit scope decision. *Refuse* means the selected artifact cannot support the requested claim; select another supported target/result, obtain an upstream fix or resize. Show the baseline diff and role-level launch diff separately. After deployment, verify admitted commands, resolved engine settings and required API behavior before claiming runtime parity. Static approval is not a live result.

## Which value survives?

`required: true` binds **recipe reproduction**, even when the rationale is tuning. Optional recipe flags also stay as rendered on Quick Deploy. Neither label establishes a universal model requirement. For customization classify the *reason* independently:

- **Model, policy and API invariants:** model/runtime maintainers establish checkpoint compatibility, approved remote code, kernels, tokenizer and dtype. The user and API owner establish required modalities, tool choice/parser and reasoning behavior. Missing evidence for a mandatory behavior holds review; a known incompatibility or policy denial refuses it.
- **Sizing assumptions:** ConfigIQ owns evaluated parallelism, memory, scheduler and cache limits. A setting can also be an invariant (e.g. a minimum context or a kernel-specific cache format). Both constraints must hold. Changing fit, batching, cache, speculation or execution behavior requires a new supported evaluation for a prediction claim.
- **Launch mechanics:** platform maintainers own rank, endpoints, TLS, probes, mounts and distributed environment. The adapter binds site resources; it does not correct engine flags. A timeout, probe budget and context limit are different controls.

| Evidence at review | Proposed action for customization |
|---|---|
| Explicit `evaluated`, recipe equal or silent | Render once from the result. Check that the effective launch preserves it. Recipe silence supplies no contrary default. |
| Explicit `evaluated` differs from recipe tuning only | Show the difference and retire the recipe fidelity/performance claim. Keep the evaluated setting if it satisfies intent. If the old value is wanted, resize with that constraint. |
| Evaluated value conflicts with a hard requirement or a platform injection | Refuse this combination. Resolve the constraint with its owner and re-evaluate; no last-writer rule. |
| `requested` | Preserve the stated value with a review label. For example, capacity sizing probes one request; the requested per-replica sequence ceiling is not measured concurrency. Require separate evidence for that claim. |
| `backend-default` | [Render a stated value; omit null][flags]. For null, verify the delegated default on the selected build before asserting agreement. Explicit `auto` is a selection policy, not proof of a concrete dtype. |
| `not-modeled`, or no corresponding engine control | Do not copy the recipe flag. Drop irrelevant tuning from the comparison with a reason. For necessary behavior, prove the effective default or obtain a supported, separately reviewed renderer setting and functional evidence. If its sizing impact cannot be represented, refuse prediction parity. |
| Missing mandatory field, malformed value or unsupported role | Refuse. An absent field is not an instruction to assume 1, false, `auto` or the recipe value. |

Use the pinned parser’s alias and boolean rules: compare `0.90` with `0.9` numerically, distinguish omitted from explicit false, preserve negation, and compare JSON objects only after proving they reach the parser as single arguments. Do not execute strings to compare them. Inspect structured settings, `extra_args`, env and trailing `$@` together. [ConfigIQ guards][flags] against short aliases, contract restatements and a second `VLLM_ADDITIONAL_ARGS`; that cannot detect a duplicate introduced by a later preset. Two equal **sources** need one writer. Two actual **occurrences** require parser evidence even if equal; refuse conflicting or ambiguous occurrences.

### Default provenance is part of the diff

Separate simulator input defaults, renderer omissions, platform injections and engine defaults. For example, the [BLIS colocated vLLM writer][scenario] uses the model block rule or 16, requested batch tokens or `max(8192, ISL)`, and requested sequence count or concurrency. It also states `PIECEWISE` graph mode. [Recommendation extraction][payload] reports stated mapped fields as evaluated, omitted mapped fields as backend defaults, and chunked prefill as not modeled. Graph mode has no dedicated [target flag][flags]. Check it separately. None of these formulas establishes a RHAII default.

For AISim, inspect the [compiled role][aisim] and actual returned source: the [field helper][helper] converts `None` to `not-modeled` even when a caller supplied a default source. Do not infer `auto` from a comment. For runtime evidence record the effective digest, entrypoint/preset hash, relevant env, checkpoint config, accelerator, parser/version documentation and resolved startup config. An unset image, version label, acknowledged override or generic upstream help alone cannot establish product-build equivalence. Unknown defaults that affect correctness or fit block sign-off; unrelated unknowns limit the stated scope.

## Trace A · Kimi-K3, RHOAI 3.6, TP8 × PP2

The [service][kimi] pins `moonshotai/Kimi-K3@f831ab66…`, serves `/models/Kimi-K3` and supplies RHAII vLLM `sha256:6685c883…` on both roles. One replica spans two eight-GPU pods. The [separate PP preset][pp] is essential; [R2](r2-kserve.md) explains lookup, merge and LWS injection. The following is the expected expansion, not captured argv:

| Stage | Leader | Worker |
|---|---|---|
| Common start | `vllm serve /mnt/models --served-model-name /models/Kimi-K3 publishers/<ns>/models//models/Kimi-K3 --port 8000` | Same; verify the literal alias formed with the leading slash. |
| Routing and widths | `--root-path /<ns>/<service> --tensor-parallel-size 8 --pipeline-parallel-size 2 --nnodes 2` | Same widths and node count, no root path |
| Rank and transport | `--node-rank 0 --master-addr 0.0.0.0`, conditional SSL refresh, certificate and key | `--node-rank ${LWS_WORKER_INDEX} --master-addr ${LWS_LEADER_ADDRESS} --headless` (expected rank 1) |
| Tail | Shared arguments below, then `$@` | Shared arguments, **another `--port 8000`**, then `$@` |

```text
--trust-remote-code --attention-backend FLASHMLA --moe-backend humming
--gpu-memory-utilization 0.90 --max-num-seqs 256 --max-model-len 131072
--max-num-batched-tokens 4096 --disable-custom-all-reduce --no-enable-flashinfer-autotune
--distributed-timeout-seconds 10800 --cpu-distributed-timeout-seconds 10800
--enable-auto-tool-choice --tool-call-parser kimi_k3 --reasoning-parser kimi_k3
```

**Quick Deploy: hold for preset and duplicate-port evidence.** The [recipe][kr] requires even the four sizing knobs and worker port. Preserve both sources; verify that the exact image accepts the repeated scalar with identical effect, or obtain a corrected upstream pair and re-pin. Do not silently deduplicate. Review remote-code approval, frontend/runner env and NCCL settings on both roles. The 4096 iteration budget does not imply a 4096 context. Block size, prefix caching, chunking and KV dtype are unstated here, not values from the Qwen fixture.

**Customization: refuse PP2 on this target** before flag rendering. Two replicas or prefill/decode cannot express these ranks. A new supported shape may be sized independently if the user accepts it. No Kimi limit above is evidence of a ConfigIQ evaluation.

## Trace B · GLM‑5.3‑Flash, RHOAI 3.6, aggregate H200 TP8

**Overlap is at model ID and shape, not verified checkpoint, prediction or deployment.** The [recipe][gr] and [manifest][gm] use `zai-org/GLM-5.3-Flash`, one replica, TP8, eight GPUs, no worker or prefill. ConfigIQ [pins BLIS 0.25.0][pin]; its [model entry][model] and [FP8 graph][graph] exist, [H200 SXM maps to `h200`][hardware], and [aggregate search][search] considers power-of-two TP with PP=DP=1. The [renderer test][test] actually exercises TP8 and checks eight GPU requests and limits. Its fixture is Qwen, not GLM. Check the [running build’s catalog][catalog] and successful candidate before asserting support for any exact workload.

**Quick Deploy launch.** The recipe records `0.31.0+rhaiv.5` (`sha256:c8d9ed84…`), but the rendered `main` omits `image`. Resolve the platform image. Verify the PVC subdirectory contents; `--revision 46a050be…` cannot attest local files. With the public [aggregate template][template], expect `vllm serve ${KSERVE_MODEL_ARGS:-/mnt/models}`, the model name and publisher alias, port 8000, namespace/service root path, conditional logging, shutdown and KV transfer arguments, `--tensor-parallel-size 8`, conditional TLS, then this payload and `$@`:

```text
--revision 46a050bec13002ad29ee795c16e61cf4fa3c4a9c --dtype bfloat16
--kv-cache-dtype fp8 --limit-mm-per-prompt '{"image":0,"video":0}'
--enable-auto-tool-choice --tool-call-parser glm47 --reasoning-parser glm47
--speculative-config '{"method":"mtp","num_speculative_tokens":3}'
```

**Customization checks, in order:**

1. The BLIS catalog revision is `eb9eb208…`, not `46a050be…`. Refuse same-checkpoint equivalence. Obtain matching evidence or identify a different custom variant explicitly.
2. For a vLLM aggregate row with one replica, TP8, PP/DP/CP/DCP 1, expert TP8 and EP1, the **topology** maps to the same tensor field and GPU count. But [BLIS recommendation construction][router] also attaches `router` with policy and digest. The [target][target] rejects a non-null router even when the user did not choose it manually. Do not strip it. Conversely, the [BLIS aggregate prediction path][predict] leaves replicas, PP and DP unstated, failing the target’s positive-integer checks. Do not splice the two endpoints. These are distinct blockers at this pin.
3. If a supported row becomes available, compare `kv_cache_dtype` to `fp8`; a null default needs proof, not substitution. FP8 weights, `bfloat16` compute and FP8 KV are three different settings. Check the text-only restriction and tool/reasoning contract independently. MTP3 is required to reproduce the candidate but is an optimization, not a universal GLM requirement. No typed MTP control in this target proves three-token speculation. Omit it for an independently sized non-MTP variant, or require matching simulation and launch support if requested. Scheduler limits absent from the recipe come only from the selected result on the custom path.

Thus there is **no derived ConfigIQ command to submit** for these traces. A future passing comparison needs the untouched selected engine, renderer output, resolved launch and corresponding evidence together.

## Decisions still needed

- **Playbooks and model owners:** publish which `required` reasons are startup constraints, API commitments or benchmark choices, scoped by revision and runtime. Who can approve variants and duplicate-flag exceptions?
- **ConfigIQ and platform owners:** decide how to preserve evaluated routing, expose complete topology across endpoints and represent material settings such as speculation. Which renderer owns PP ranks and worker-specific arguments?
- **Runtime and adapter owners:** define acceptable proof for platform-selected images, dynamic defaults and equivalent checkpoint contents, and when a custom artifact may be reviewed without a performance claim. Obtain matching Kimi and aggregate results before enabling any combined claim.

[contract]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/README.md#L241-L276
[target]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/llmisvc.py#L344-L430
[topology]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/llmisvc.py#L119-L167
[flags]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/deploy/llmisvc.py#L68-L238
[scenario]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/blis/scenario.py#L274-L294
[payload]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/blis/service.py#L1469-L1559
[aisim]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/app.py#L5057-L5145
[helper]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/app.py#L5031-L5035
[kimi]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml
[pp]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/config/pp-worker-llmisvcconfig.yaml
[kr]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/recipe.yaml
[gr]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/recipe.yaml
[gm]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/glm-5.3-flash/recipes/h200-x8-tp8-mtp3-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml
[pin]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/Containerfile#L79-L82
[model]: https://github.com/inference-sim/inference-sim/blob/b6f672478b57412bdf19102b7ed315a7070da107/substrate/catalog/models/glm-5.3-flash/model.yaml
[graph]: https://github.com/inference-sim/inference-sim/blob/b6f672478b57412bdf19102b7ed315a7070da107/substrate/catalog/models/glm-5.3-flash/graph.yaml#L1-L20
[hardware]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/blis/catalog.py#L55-L80
[search]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/README.md#L1016-L1027
[test]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tests/unit/tools/test_deploy_llmisvc.py#L182-L195
[catalog]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/README.md#L97-L139
[template]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/config/llmisvcconfig/config-llm-template.yaml#L210-L267
[router]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/blis/service.py#L1561-L1630
[predict]: https://github.com/redhat-performance/configiq/blob/f038af14906975fc2ef4343aaad6a4fec6c22132/services/aisimulators/tools/api_service/app.py#L5184-L5223
