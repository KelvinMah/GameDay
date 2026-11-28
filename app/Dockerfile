# syntax=docker/dockerfile:1.7
# ---- build stage: resolve wheels once, keep compilers out of the runtime image
FROM python:3.12-slim AS build
WORKDIR /build
COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt

# ---- test stage: `docker build --target test .` runs the suite inside the image
FROM python:3.12-slim AS test
WORKDIR /srv
COPY requirements-dev.txt requirements.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY . .
RUN python -m pytest -q

# ---- runtime stage
FROM python:3.12-slim AS runtime
ARG APP_VERSION=dev
ARG GIT_SHA=unknown
# GameDay fault builds: `--build-arg FAIL_HEALTHCHECK=true` (rejected by the
# deploy gate) or `--build-arg FAIL_AFTER_SECONDS=60` (passes the gate, then
# degrades, so the watchdog/bake rollback has to catch it).
ARG FAIL_HEALTHCHECK=false
ARG FAIL_AFTER_SECONDS=0
ENV FAIL_HEALTHCHECK=${FAIL_HEALTHCHECK} \
    FAIL_AFTER_SECONDS=${FAIL_AFTER_SECONDS}
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    APP_VERSION=${APP_VERSION} \
    GIT_SHA=${GIT_SHA}

LABEL org.opencontainers.image.title="gameday" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}"

RUN groupadd --system app && useradd --system --gid app --home /srv app
WORKDIR /srv
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-index /wheels/* && rm -rf /wheels
COPY --chown=app:app gameday ./gameday
COPY --chown=app:app wsgi.py gunicorn.conf.py ./

USER app
EXPOSE 8080

# Docker marks the container unhealthy after 3 failed probes; the on-host
# watchdog and the deploy gate both read this status.
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2).status == 200 else 1)"

CMD ["gunicorn", "-c", "gunicorn.conf.py", "wsgi:app"]
