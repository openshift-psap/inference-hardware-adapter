FROM quay.io/openshift/origin-cli@sha256:bd267b71ced377a02c5cd863af60fe040fba25bfe83570ac79e1997ab81dc23a AS cli
FROM ghcr.io/astral-sh/uv@sha256:58ca64e5c85c084cb1f4b30c6bf51a1120305eb1bf3d059f5b853c963ab97f66 AS uv
FROM docker.io/library/python@sha256:2b4f19dae3a777dfc3b76730bda1e82e1f66ab2a2686fa93ca78edbfb4f04ffe AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /opt/adapter
COPY pyproject.toml uv.lock ./
COPY src/inference_hardware_adapter/ src/inference_hardware_adapter/
RUN uv sync --locked --no-dev --no-editable --no-cache

FROM docker.io/library/python@sha256:2b4f19dae3a777dfc3b76730bda1e82e1f66ab2a2686fa93ca78edbfb4f04ffe
COPY --from=cli /usr/bin/oc /usr/local/bin/oc
COPY --from=build /opt/adapter/.venv /opt/adapter/.venv
COPY LICENSE /usr/share/licenses/inference-hardware-adapter/LICENSE
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 65532
ENTRYPOINT ["/opt/adapter/.venv/bin/adapter"]
