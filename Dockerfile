# =========================
# Build stage
# =========================
FROM python:3.12.3 AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    patchelf \
    && rm -rf /var/lib/apt/lists/*

# Copy application source code and dependencies
COPY . .

# Install all application dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Install Nuitka
RUN pip install --no-cache-dir nuitka


# =========================
# Compile application modules (protected source code)
# =========================

# Every module in these folders is compiled, so new files need no changes here.
# frontend/app.py and frontend/pages stay as source: Streamlit runs them as scripts.
# The .pyi stubs Nuitka writes list every function name, so they are deleted.
RUN set -e; \
    for module in $(find backend database frontend/components frontend/paths.py frontend/api_client.py \
        -name "*.py" ! -name "__init__.py"); do \
        python -m nuitka \
            --module \
            --remove-output \
            --output-dir="/build/compiled/$(dirname "$module")" \
            "$module"; \
    done; \
    for package in backend backend/api database frontend frontend/components; do \
        touch "/build/compiled/$package/__init__.py"; \
    done; \
    find /build/compiled -name "*.pyi" -delete


# =========================
# MySQL stage
# =========================
FROM mysql:8.0 AS mysql-db

# The schema is created by database/migrations when the API starts.
# MYSQL_DATABASE (config/.env) creates the empty database and its user.


# =========================
# Runtime app stage
# =========================

FROM python:3.12.3-slim AS app

WORKDIR /app

ENV PYTHONPATH=/app

RUN apt-get update && apt-get install -y \
    curl \
    default-mysql-client \
    && rm -rf /var/lib/apt/lists/*


# =========================
# Python dependencies
# =========================

COPY --from=builder /build/requirements.txt /tmp/requirements.txt

RUN pip install --no-cache-dir -r /tmp/requirements.txt


# =========================
# Compiled modules (protected)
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
# Runtime Configuration Files (uncompiled - mounted via docker-compose)
# =========================
# The following files are NOT included in this image:
# - config.yml: Application configuration paths
# - .env: Environment variables (DB credentials, API URLs)
# These are mounted at runtime to allow on-site modification without rebuild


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
