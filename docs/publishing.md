# Publishing the adapter image

## First verified image · 18 December 2026

[Run 50319240318](https://github.com/thameem-abbas/inference-hardware-adapter/actions/runs/50319240318)
published commit `036a8759f45f1e03d8956209a6c5e20e59952e0c`. An anonymous
pull by digest, source and revision label checks, non-root CLI smoke test
and Helm lint passed. Pin this value in your site file:

```yaml
refresh:
  image: ghcr.io/thameem-abbas/inference-hardware-adapter@sha256:046b3c866fd8000f09bb147eea5b8fc6faa976aa03c553e74f55327a6f146a4a
```

The pin alone leaves refresh disabled. Follow the [Helm guide](../deploy/README.md)
to enable the suspended template and scope project access.

## Workflow

The [GitHub Actions workflow](../.github/workflows/adapter-image.yml) builds
the adapter CLI and `oc` for Linux amd64. The passive RHAII collector is a
separate project with its own release process.

| Event | Result |
|---|---|
| Pull request | Tests and Helm lint, no registry writes |
| Push to `main` changing build, code, tests or deployment files | `ghcr.io/thameem-abbas/inference-hardware-adapter:sha-<full-commit>` |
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
  "ghcr.io/thameem-abbas/inference-hardware-adapter@${DIGEST}" \
  shared --help
```

GitHub package visibility is separate from repository visibility. On the
first publication, open the package's **Package settings → Change visibility**
and select **Public** if anonymous pulls are needed. Otherwise configure
image pull access for the refresh service account. Keep operator values,
credentials and live snapshots out of source control.
