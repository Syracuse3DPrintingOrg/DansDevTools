# Build from the repository root:
#   docker build -f deploy/Dockerfile --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t ddt:<version> .

FROM python:3.14-slim
ARG GIT_SHA=unknown
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client && rm -rf /var/lib/apt/lists/* \
 # ssh refuses to run for a uid with no passwd entry; 99:100 matches Unraid's nobody:users.
 && useradd --uid 99 --gid 100 --home-dir /tmp --no-create-home --shell /usr/sbin/nologin ddt
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /usr/local/bin/uv
WORKDIR /app
COPY console/pyproject.toml console/uv.lock console/.python-version /app/
RUN UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never uv sync --frozen --no-dev --no-install-project \
      --python /usr/local/bin/python3 --compile-bytecode && rm -rf /root/.cache
COPY DISCLAIMER.md LICENSE THIRD_PARTY.md /app/
COPY licenses /app/licenses
# The modules that come with DDT, which the console publishes to itself when it starts.
COPY benchkit /app/benchkit
COPY sitepanel /app/sitepanel
COPY tools /app/tools
COPY ddtlib /app/ddtlib
COPY console/ddt_console /app/ddt_console
RUN install -d -m 700 -o 99 -g 100 /data
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    DDT_DATA_DIR=/data \
    DDT_SECRETS_DIR=/secrets \
    DDT_LISTEN=0.0.0.0 \
    DDT_PORT=8000 \
    APP_COMMIT=${GIT_SHA}
USER 99:100
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/ddt/healthz', headers={'Host': 'localhost'}), timeout=4).status == 200 else 1)"]
# One worker on purpose: the device checks and the job runner live in this process.
CMD ["python", "-m", "ddt_console"]
