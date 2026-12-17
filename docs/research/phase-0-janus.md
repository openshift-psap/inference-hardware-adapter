# Phase 0 · Janus live run

17 December 2026, 17:40:59 UTC · `kimi-k3/kimi-k3-vllm-h200-pp2-tp8` · UID `287a8460-50a9-44be-90f9-dd46d34b6395`

The reviewed [shared-RDMA fixture](../../fixtures/kimi-k3/rhoai-3.6/janus-shared-rdma.yaml) was submitted unchanged after all 16 H200s reported zero usage, no competing claims or network workloads were found, and no user RDMA contexts or transmit activity were observed. The pinned checkpoint reported 2/2 copies available.

- KServe combined presets, reconciled one LeaderWorkerSet and placed ranks 0 and 1 on separate H200 nodes. The initial unbound PVC warning cleared when the controller-managed cache claim bound.
- Both admitted `main` containers matched the fixture's image, resource requests and limits and all 11 supplied environment values. Each saw eight GPU devices, a read-only model mount with 96 safetensors files and a readable `kimi_k3` model config.
- Each pod received the eight persistent Multus attachments as `rail0`–`rail7`. All eight HCA port-1 GID index 3 netdevice mappings per pod were RoCEv2. This establishes exposure, not the transport used by the runtime.
- The worker logged a duplicate `--port` warning and continued into model configuration. Preserve the original argument list when reproducing this run.

## Result · live inference passed

KServe reported `Ready=True` at 18:05:42 UTC, **24m 43s after creation**. Both pods were 1/1 with zero restarts. PP0 reported model loading in approximately 549 seconds (96.77 GiB per rank), PP1 in 1,239 seconds (96.45 GiB per rank). PP1 continued reading checkpoint shards during the apparent GPU idle period.

Both pods logged NCCL send and receive channels using `NET/IB/.../GDRDMA` on the RoCE setup. This is runtime transport evidence, not a per-pair GPU-buffer benchmark.

The gateway's `/v1/chat/completions` endpoint returned HTTP 200 for `/models/Kimi-K3` and answered “Reply with just the number: what is 17 plus 25?” with `42` (`finish_reason: stop`). The response fingerprint was `vllm-0.31.0+rhaiv.8-tp8-pp2-9a685619`. The gateway presented a self-signed certificate; the successful smoke request used certificate verification disabled, without credentials. The leader logged the matching HTTP 200. This verifies the manually adapted serving path, not production TLS trust, performance parity or automatic adapter generation.

## Teardown

After inference, the service was deleted with foreground cascading. The LeaderWorkerSet and both pods were gone. All 16 GPUs reported 0 MiB used and 0% utilization. Both nodes' network snapshots matched their pre-deployment baselines exactly, including all 16 active ports, interface names, addresses, NetworkManager profile UUIDs and route metrics. The eight persistent NADs and both cached checkpoint copies remained available.
