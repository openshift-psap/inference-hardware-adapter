# Transfer review · inference-hardware-adapter

**Current home:** public at `thameem-abbas/inference-hardware-adapter`.
**Proposed destination:** `openshift-psap/inference-hardware-adapter` after
maintainer acceptance. Retain Git history and Apache-2.0 licensing. The Playbooks reference and its adapted copy carry the [upstream MIT notice](../fixtures/kimi-k3/rhoai-3.6/LICENSE.playbooks).

## Evidence for maintainers

- [Phase 0](research/phase-0-janus.md): the manually adapted Kimi-K3 TP8 × PP2 service served a correct response across two H200 nodes. The workload was removed and all GPUs released.
- [Golden comparison](../fixtures/kimi-k3/rhoai-3.6/README.md): immutable source, target and expected changes. The [adaptation matrix](research/r1-adaptation-matrix.md) describes which site substitutions are permitted.
- [Research index](research/README.md): R1–R7 findings. Neither a general-purpose adapter implementation nor SR-IOV, InfiniBand, throughput parity or automatic eligibility is claimed.

## Decisions before handover

- [ ] Playbooks and ConfigIQ reviewers agree on artifact ownership, intent-only handoff, and how to distinguish a missing site binding from a sizing mismatch.
- [ ] Review one positive comparison, one missing-binding refusal and one customization handoff. Record which are design examples versus executed checks.
- [ ] Receiving maintainers confirm repository name, visibility, maintainers, contract ownership and licensing. Review the full history for publication, including lab identifiers, node/network details and links.
- [ ] Transfer through GitHub after acceptance. Verify default branch and commit IDs, repository access and visibility. Update workspace registration, remotes and consumer documentation.
