#!/bin/bash
# Install DroVision on a site laptop from a deploy_bundle folder
# (made by scripts/bundle.sh). Run it inside the bundle folder:
#
#   bash scripts/install.sh      (bash: copying from Windows may drop the +x bit)
#
# Airflow must already be running: its network is joined by the API.

set -e
cd "$(dirname "$0")/.."

echo "🛠️  Drovision Install Script"
echo "==========================="
echo ""

if [ ! -f SHA256SUMS ] || [ ! -d images ]; then
    echo "❌ Run this from a deploy_bundle folder (made by scripts/bundle.sh)."
    exit 1
fi

# 1. A bad copy of an image file shows up here, before anything is loaded
echo "🔎 Checking the image files (takes a few minutes)..."
if ! sha256sum --quiet -c SHA256SUMS; then
    echo "❌ Some image files differ from the bundle. Copy the folder again."
    exit 1
fi
echo "   All image files OK."
echo ""

# 2. Windows line endings and lost execute bits, from copying through Windows
sed -i 's/\r$//' scripts/*.sh config/config.yml docker-compose.yml .env.example
chmod +x scripts/*.sh
source scripts/images.sh

# 3. Images
for tar in images/drovision.tar images/pipelines.tar; do
    if [ -f "$tar" ]; then
        echo "📥 Loading $tar..."
        docker load -i "$tar"
    fi
done
echo ""

# 4. Configuration: new passwords for every site
if [ ! -f config/.env ]; then
    cp .env.example config/.env
    echo "⚠️  Created config/.env from .env.example."
    echo "   Set every password in config/.env (DB_USER/DB_PASSWORD/DB_NAME must equal"
    echo "   MYSQL_USER/MYSQL_PASSWORD/MYSQL_DATABASE), the AIRFLOW_* credentials and"
    echo "   SOLAR_PROCESSING_DAG_ID, then run this script again."
    exit 1
fi
if grep -q "your_password_here" config/.env; then
    echo "❌ config/.env still contains placeholder passwords. Edit it, then run this script again."
    exit 1
fi

# 5. Data folders from config/config.yml, writable by Airflow
for dir in /data/EGAT/inspections/row /data/EGAT/inspections/output/row /data/solar; do
    if [ ! -d "$dir" ]; then
        echo "📁 Creating $dir (sudo)..."
        sudo mkdir -p "$dir"
        sudo chown -R "$USER": /data
    fi
done

# 6. Harbor images: pulled separately, so only reported here
missing=()
for image in "${HARBOR_IMAGES[@]}"; do
    docker image inspect "$image" > /dev/null 2>&1 || missing+=("$image")
done
trt_found=false
for entry in "${TRT_TAGS[@]}"; do
    if docker image inspect "$TRT_IMAGE_PREFIX-${entry%%:*}:$TRT_IMAGE_VERSION" > /dev/null 2>&1; then
        trt_found=true
    fi
done
if [ ${#missing[@]} -gt 0 ] || [ "$trt_found" = false ]; then
    echo ""
    echo "⚠️  Pipeline images still missing (DroVision starts, but these DAG tasks will fail):"
    for image in "${missing[@]}"; do
        echo "   docker pull $image"
    done
    if [ "$trt_found" = false ]; then
        echo "   and ONE of these, by the GPU's CUDA version (nvidia-smi):"
        for entry in "${TRT_TAGS[@]}"; do
            echo "     docker pull $TRT_IMAGE_PREFIX-${entry%%:*}:$TRT_IMAGE_VERSION   # ${entry#*:}"
        done
    fi
    echo ""
fi

# 7. Start, then wait for the health checks
./scripts/deploy.sh start

echo "⏳ Waiting for the containers to become healthy..."
for _ in $(seq 1 40); do
    unhealthy=$(docker compose ps --format '{{.Health}}' | grep -vc '^healthy$' || true)
    total=$(docker compose ps -q | wc -l)
    if [ "$total" -eq 3 ] && [ "$unhealthy" -eq 0 ]; then
        break
    fi
    sleep 5
done
docker compose ps
echo ""

if curl -fsS http://localhost:8000/health > /dev/null; then
    echo "✅ DroVision is installed and healthy."
    echo "   UI: http://localhost:8501 (open it in the Windows browser)"
    echo "   Remaining site setup: see the checklist in BUNDLE.txt"
else
    echo "❌ The API does not answer at http://localhost:8000/health."
    echo "   Check: docker compose logs drovision-api"
    exit 1
fi
