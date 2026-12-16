📁 good_EO · 33 files · 135.4 MB# =========================
# Build stage
# =========================
FROM python:3.12.3 AS builder

# true: compile the modules with Nuitka (release images for export, slow).
# false: ship them as plain .py (development, fast). See scripts/build.sh --release.
ARG COMPILE=false

WORKDIR /build

RUN apt-get update && apt-get install -y \
    build-essential \
    patchelf \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first, so that a code change does not reinstall them
COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN if [ "$COMPILE" = "true" ]; then pip install --no-cache-dir nuitka; fi

# Copy application source code
COPY . .


# =========================
# Application modules (compiled for release builds)
# =========================

# Every module in these folders is included, so new files need no changes here.
# frontend/app.py and frontend/pages stay as source: Streamlit runs them as scripts.
# The .pyi stubs Nuitka writes list every function name, so they are deleted.
RUN set -e; \
    for module in $(find backend database frontend/components frontend/paths.py frontend/api_client.py \
        -name "*.py" ! -name "__init__.py"); do \
        if [ "$COMPILE" = "true" ]; then \
            python -m nuitka \
                --module \
                --remove-output \
                --output-dir="/build/compiled/$(dirname "$module")" \
                "$module"; \
        else \
            mkdir -p "/build/compiled/$(dirname "$module")"; \
            cp "$module" "/build/compiled/$module"; \
        fi; \
    done; \
    for package in backend backend/api database frontend frontend/components; do \
        touch "/build/compiled/$package/__init__.py"; \
    done; \
    find /build/compiled -name "*.pyi" -delete


# =========================
# MySQL stage
# =========================
FROM mysql:8.0 AS mysql-db

# Plain MySQL under this project's own image name (drovision-mysql), so that
# `docker save` exports it together with the app for an offline site.
# The schema is created by database/migrations when the API starts.
# MYSQL_DATABASE (config/.env) creates the empty database and its user.


# =========================
# Runtime app stage
# =========================

FROM python:3.12.3-slim AS app

# Check before export:
#   docker image inspect -f '{{ index .Config.Labels "drovision.compiled" }}' drovision-drovision-app
ARG COMPILE=false
LABEL drovision.compiled=$COMPILE

WORKDIR /app

ENV PYTHONPATH=/app

# curl: the healthchecks here and in docker-compose.yml
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*


# =========================
# Python dependencies
# =========================

COPY --from=builder /build/requirements.txt /tmp/requirements.txt

RUN pip install --no-cache-dir -r /tmp/requirements.txt


# =========================
# Application modules (compiled in release builds)
# =========================

COPY --from=builder /build/compiled/ /app/

# Read by database/migrate.py when the API starts
COPY --from=builder /build/database/migrations /app/database/migrations


# =========================
# Streamlit entrypoint, pages and assets
# =========================

COPY --from=builder /build/frontend/app.py /app/frontend/app.py

COPY --from=builder /build/frontend/pages /app/frontend/pages

COPY --from=builder /build/frontend/assets /app/frontend/assets

COPY --from=builder /build/.streamlit /app/.streamlit


# =========================
# Runtime configuration (not in the image)
# =========================
# docker-compose.yml supplies it to the API container, so it can be changed
# on site without a rebuild:
# - config/config.yml: mounted read-only at /app/config/config.yml
# - config/.env: passed as environment variables (env_file)


# =========================
# Streamlit
# =========================

EXPOSE 8501

HEALTHCHECK \
    --interval=30s \
    --timeout=10s \
    --start-period=30s \
    --retries=3 \
    CMD curl --fail http://localhost:8501/_stcore/health || exit 1

ENTRYPOINT ["streamlit", "run", "/app/frontend/app.py", "--server.port=8501", "--server.address=0.0.0.0"]
