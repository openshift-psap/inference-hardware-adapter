# R2 · Kimi-K3 PP2 × TP8 on RHOAI 3.6

**The serving manifest alone is insufficient.** The [pinned Kimi manifest][manifest] supplies two `main` containers but no launch commands. The [recipe guide][guide] requires a separate, controller-wide [PP preset][pp]. Public [ODH KServe `odh-v3.6`][odh] selects that name but its [default bundle][bundle] omits it. The [multi-node CUDA config][cuda] advertises data parallelism and supplies image placeholders, not PP commands; the manifest has no `baseRefs` selecting it. An existing Janus preset needs a content check. These public pins are not evidence of the installed build or successful admission.

## Expected expansion

1. **Admission and lookup.** The [v1alpha2 validator][validation] requires worker parallelism, accepts positive pipeline without data parallelism and rejects changes to computed group size. With `worker`, no prefill and PP2, [selection][select] requests `${CONFIG_PREFIX}config-llm-worker-pipeline-parallel` ([prefix][prefix], [status resolution][pin]). [Lookup][lookup] prefers the service namespace over the KServe system namespace; missing config blocks reconciliation. The guide’s `v3-6-0-kserve-` is an example. Only prefix and namespace are installation substitutions; preserve runtime shell variables.
2. **Merge and render.** [Service last][merge], [strategic merge][patch] by container name: the preset contributes commands and TLS-aware leader `/health` probes; the service supplies the digest, env, `/dev/shm` and leader probe overrides (startup 1440 × 10 s, readiness timeout 7200 s). Both commands consume `VLLM_ADDITIONAL_ARGS`; the worker’s extra `--port 8000` repeats the preset flag. Verify acceptance by the pinned engine. KServe [dry-runs the rendered service][dryrun] through admission. A client’s server dry-run of the original service does not run reconciliation or admit child Pods.
3. **Group and ranks.** [LWS construction][lws] copies `replicas: 1`, uses `LeaderCreated` and [size = pipeline][size], hence one leader plus one worker, **not** 16 Pods. The [PP commands][pp] run `vllm serve /mnt/models` with TP8, PP2, `--nnodes 2`; leader rank 0 binds `0.0.0.0`, worker runs `--headless` with rank `${LWS_WORKER_INDEX}` (expected 1) and master `${LWS_LEADER_ADDRESS}`. The [LWS Pod webhook][webhook] [injects these and `LWS_GROUP_SIZE`][env] (expected 2); the preset derives `--nnodes` from PP, not that variable. LWS v1.0.0 is the [source dependency][dep], not a Janus version claim.
4. **Resources and network.** `spec.template` and `spec.worker` are separate [PodSpecs][types]. KServe [deep-copies each][roles] into `spec.leaderWorkerTemplate.{leaderTemplate,workerTemplate}.spec` and attaches model artifacts to both. Set selectors and `main.resources` on **both**; TP does not allocate GPUs. Each source role requests 32 CPU, 512Gi and eight composite units; limits are 512Gi and eight composite units. Remove composite keys from both maps on both roles; merging new resource keys need not remove old ones. Check for eight dedicated GPUs per Pod and only the approved RDMA quantity.
5. **Multus.** The source declares no network attachment. If required, top-level `metadata.annotations["k8s.v1.cni.cncf.io/networks"]` is [allowlisted][metadata] onto the LWS object and both Pod templates. `spec.annotations` also [reaches both Pod templates][roles] ([exclusions][exclude]); choose one source. Neither PodSpec has nested `metadata`. Propagation alone neither assigns NICs nor proves which admission component adds resources.

## Evidence needed from live R1

- Controller and LWS image revisions, effective prefix/system namespace, service status config pins or applied refs if available, and exact matching PP config in both lookup namespaces. Compare commands, TLS, probes and any resource defaults against [the prerequisite][pp].
- Site-approved network attachment or existing host exposure, NAD resource annotation and resource injector policy if applicable, RDMA units per Pod and single writer. Confirm exact [checkpoint cache on both nodes][guide] and access for the assigned UID.
- Where available, compare rendered LWS with **both admitted Pods**: selectors, distinct nodes, final resource maps/claims, network annotations/status and visible NICs, model mounts, image, rank/env and launch logs. Capture admission denials or missing evidence. Ready and a successful inference remain [Phase 0 live gates](../phase-0-multi-node-manifests.md).

[manifest]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/manifests/rhoai-3.6/llminferenceservice.yaml
[guide]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/guides/rhoai-3.6.md#L21-L76
[pp]: https://github.com/openshift-psap/inference-playbooks/blob/71f55b0b5dbc51fface35740fcde21e7924fdc2f/models/kimi-k3/recipes/h200-x8-pp2-tp8-8k1k/config/pp-worker-llmisvcconfig.yaml#L1-L71
[odh]: https://github.com/opendatahub-io/kserve/tree/756aaf9a141ec5f384b4198fc43a69a80d7fff4b
[bundle]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/config/llmisvcconfig/kustomization.yaml
[cuda]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/config/overlays/odh/accelerators/nvidia-cuda-config-llm-multi-node-template.yaml
[validation]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/apis/serving/v1alpha2/llm_inference_service_validation.go#L291-L394
[select]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/config_merge.go#L772-L784
[prefix]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/config_merge.go#L65-L113
[pin]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/config_merge.go#L1687-L1700
[lookup]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/config_merge.go#L1495-L1518
[merge]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/config_merge.go#L819-L908
[patch]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/config_merge.go#L1576-L1625
[dryrun]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/config_merge.go#L492-L535
[lws]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/workload_multi_node.go#L140-L234
[size]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/apis/serving/v1alpha2/llm_inference_service_types_func.go#L81-L117
[webhook]: https://github.com/kubernetes-sigs/lws/blob/588881cada4fcc145e83eced00b88af920892ec6/pkg/webhooks/pod_webhook.go#L174-L236
[env]: https://github.com/kubernetes-sigs/lws/blob/588881cada4fcc145e83eced00b88af920892ec6/pkg/utils/pod/pod_utils.go#L161-L205
[dep]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/go.mod#L72
[types]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/apis/serving/v1alpha2/llm_inference_service_types.go#L176-L194
[roles]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/workload_multi_node.go#L239-L330
[metadata]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/workload_multi_node.go#L939-L972
[exclude]: https://github.com/opendatahub-io/kserve/blob/756aaf9a141ec5f384b4198fc43a69a80d7fff4b/pkg/controller/v1alpha2/llmisvc/workload.go#L48-L54
