# Publishing the adapter and collector images

The [package transfer](https://github.com/openshift-psap/inference-hardware-adapter/actions/runs/50716464073)
copied Alpha 5 and the passive collector checkpoint without rebuilding them.
Both are public and linked to this repository. Their original source labels
and digests are preserved. Older runs below record historical digests only.

## Alpha 5 · 20 December 2026

The [prerelease](https://github.com/openshift-psap/inference-hardware-adapter/releases/tag/v0.1.0-alpha.5)
includes the `0.1.0a5` Python wheel and `0.1.0-alpha.5` Helm chart.
[Tag run 50700044439](https://github.com/openshift-psap/inference-hardware-adapter/actions/runs/50700044439)
published `b3728f9`. Anonymous registry inspection verified the revision
and image digest. The isolated wheel reproduced the 19-entry Janus
[offline matching](shared-inventory.md#export-capabilities-for-offline-matching)
results. This release does not change the existing Janus installation.

```yaml
refresh:
  image: ghcr.io/openshift-psap/inference-hardware-adapter@sha256:ee947ee417940311a4098f416902a52b39b2358eb7dd45849b43c1fd043b3db9
```

## Janus alpha 4 · 20 December 2026

[Run 50674991500](https://github.com/openshift-psap/inference-hardware-adapter/actions/runs/50674991500)
published `c2af867` (adapter `0.1.0a4`, chart `0.1.0-alpha.4`). The
[resolver rollout](research/janus-helm.md#alpha-4-resolver-upgrade) used:

`sha256:0f97dee690392374d23c9bb836ba867758f272db8bf48c4b6607c3ec8b0ac61b`

## Janus alpha 3 · 18 December 2026

[Run 50372481735](https://github.com/openshift-psap/inference-hardware-adapter/actions/runs/50372481735)
published `a1b2447` (adapter `0.1.0a3`, chart `0.1.0-alpha.3`). The
[provider-aware catalog rollout](research/janus-helm.md#alpha-3-infrastructure-metadata)
used this refresh image:

`sha256:3b9c1001cc4c8e39d0fdd1f910f6d9b684acfd74520871f80aa8dd7554cccf14`

## Janus alpha 2 · 18 December 2026

[Run 50346940201](https://github.com/openshift-psap/inference-hardware-adapter/actions/runs/50346940201)
published `6c0a2c7` (adapter `0.1.0a2`, chart `0.1.0-alpha.2`). The
[Janus upgrade](research/janus-helm.md#alpha-2-publication) used this pin:

`sha256:14c752f419257a33e6e4246ef6d35bdfd033024b65fabd2b29bcf5abecea4f2a`

## First verified image · 18 December 2026

[Run 50319240318](https://github.com/openshift-psap/inference-hardware-adapter/actions/runs/50319240318)
published commit `036a8759f45f1e03d8956209a6c5e20e59952e0c`. An anonymous
pull by digest, source and revision label checks, non-root CLI smoke test
and Helm lint passed. Historical pin (predates the whole-node policy):

`sha256:046b3c866fd8000f09bb147eea5b8fc6faa976aa03c553e74f55327a6f146a4a`

The pin alone leaves refresh disabled. Follow the [Helm guide](../deploy/README.md)
to enable the suspended template and scope project access.

## Passive collector

Until upstream ships the inventory command, the adapter uses the
[RHAII fork checkpoint](https://github.com/thameem-abbas/rhaii-cluster-validation/tree/d25ceadc667b32919e862f4674b54d4bfd62acfd)
when an operator selects `--collect-image fork`. The collector is a separate
Linux amd64 image, **not** the Helm refresh image:

```text
ghcr.io/openshift-psap/rhaii-inventory@sha256:d9188e6107aa191180d098d40298a6be644a4e3cefa49c9aecfa0df02f364610
```

[Fork run 50320732761](https://github.com/thameem-abbas/rhaii-cluster-validation/actions/runs/50320732761)
published the image. Anonymous pull, revision labels, non-root execution
and snapshot decoding were verified on a CPU host. The public digest also
passed passive collection on both Janus GPU guests with a restricted
launcher. For a future version, verify a
new image and change the digest and source revision together in
[`collector.py`](../src/inference_hardware_adapter/collector.py).
Refresh the snapshot set and review affected bindings after changing pins.

## Workflow

The [GitHub Actions workflow](../.github/workflows/adapter-image.yml) builds
the adapter CLI and `oc` for Linux amd64. The passive RHAII collector is a
separate project with its own release process.

| Event | Result |
|---|---|
| Pull request | Tests and Helm lint, no registry writes |
| Push to `main` changing build, code, tests or deployment files | `ghcr.io/openshift-psap/inference-hardware-adapter:sha-<full-commit>` |
| Manual **Adapter image** run on `main` | Rebuild the selected commit tag |
| Push `vX.Y.Z` or `vX.Y.Z-prerelease` | Publish that exact release tag |

The image job uses GitHub's short-lived workflow token with `packages: write`.
The build context contains only the tracked `Containerfile`, Python package,
dependency metadata and license. The image carries source and revision labels.
The deployment chart version, Python version and image tag are independent.
Never rely on a mutable tag as the Helm deployment pin.

After a successful run, copy the `refresh.image` digest from the Actions
summary. Verify the image from a clean environment with no registry login:

```sh
podman run --rm --pull=always \
  "ghcr.io/openshift-psap/inference-hardware-adapter@${DIGEST}" \
  shared --help
```

GitHub package visibility is separate from repository visibility. On the
first publication, open the package's **Package settings → Change visibility**
and select **Public** if anonymous pulls are needed. Otherwise configure
image pull access for the refresh service account. Keep operator values,
credentials and live snapshots out of source control.
