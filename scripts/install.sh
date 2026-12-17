#!/bin/bash
# Install or update DroVision on a site laptop. Run it inside the bundle folder
# (made by scripts/bundle.sh). INSTALL.md lists the steps that come before it.
#
#   bash scripts/install.sh      (bash: copying from Windows may drop the +x bit)
#
# Safe to run again: it stops at the first problem, says how to fix it, and
# never changes an existing config/.env.

set -e
cd "$(dirname "$0")/.."
BUNDLE_DIR="$PWD"

DEPLOY=/deployment
DATA=/data
AIRFLOW_DIR="$DEPLOY/solar/airflow/Airflow"
TRIGGER_DIR="$DEPLOY/EGAT/EGAT_BDM_Trigger"
AIRFLOW_HOST_URL=http://localhost:8082
DB_VOLUME=drovision_drovision_db_data
DAGS=(SolarPreprocessingPipeline SolarWorkflowPipeline EGATWorkflowPipeline)

step() { echo ""; echo "▶ $*"; }
die() { echo ""; echo "❌ $1"; shift; [ $# -eq 0 ] || printf '   %s\n' "$@"; exit 1; }

echo "🛠️  Drovision Install Script"
echo "==========================="

if [ ! -f SHA256SUMS ] || [ ! -d images ]; then
    die "Run this from a deploy_bundle folder (made by scripts/bundle.sh)."
fi

# Windows line endings and lost execute bits, from copying through Windows
sed -i 's/\r$//' scripts/*.sh config/config.yml docker-compose.yml .env.example \
    SHA256SUMS solar/config/config.yaml solar/dags/*.py
chmod +x scripts/*.sh
source scripts/images.sh

# ---------------------------------------------------------------------------
step "1/6 Checking this laptop"
missing=()
warnings=()

case "$BUNDLE_DIR" in
    /mnt/*) missing+=("This folder is on a Windows drive. Copy it into WSL, for example to ~/drovision") ;;
esac

if ! docker info > /dev/null 2>&1; then
    missing+=("Docker does not answer: start it, and add yourself to the docker group (INSTALL.md, part B)")
else
    docker compose version > /dev/null 2>&1 || missing+=("docker compose plugin (INSTALL.md, part B)")
    docker info --format '{{json .Runtimes}}' | grep -q '"nvidia"' \
        || missing+=("NVIDIA Container Toolkit (INSTALL.md, part B)")
    for image in "${AIRFLOW_IMAGES[@]}"; do
        docker image inspect "$image" > /dev/null 2>&1 \
            || missing+=("Image $image: docker load -i airflow_images.tar (INSTALL.md, step 2)")
    done
fi

cuda=""
if ! nvidia-smi > /dev/null 2>&1; then
    missing+=("NVIDIA driver: nvidia-smi does not work in this terminal. Install the driver in Windows")
else
    cuda=$(nvidia-smi | sed -nE 's/.*CUDA[^:|]*Version *: *([0-9]+\.[0-9]+).*/\1/p' | head -1)
    [ -n "$cuda" ] || missing+=("CUDA version: nvidia-smi does not show one. Update the NVIDIA driver")
fi

for path in \
    "$AIRFLOW_DIR/docker-compose.yml" \
    "$AIRFLOW_DIR/configs" \
    "$AIRFLOW_DIR/dags/modules/utility.py" \
    "$AIRFLOW_DIR/dags/json_utils" \
    "$AIRFLOW_DIR/dags/dronet/solar/SolarWorkflowPipeline.py" \
    "$AIRFLOW_DIR/dags/dronet/EGAT/EGATWorkflowPipeline.py" \
    "$DEPLOY/solar/models/EGAT_Solar_Detector/rfdetr-small_0_FP16.json" \
    "$DEPLOY/solar/models/EGAT_Solar_Detector/rfdetr-small_0_FP16.engine" \
    "$DEPLOY/solar/models/EGAT_Solar_Classifier/efficientnet_b0_0_FP16.json" \
    "$DEPLOY/solar/models/EGAT_Solar_Classifier/efficientnet_b0_0_FP16.engine" \
    "$DEPLOY/EGAT/EGAT_BDM_P3/Config/InspectRow.xml" \
    "$DEPLOY/EGAT/EGAT_BDM_P3/Config/EGAT_Row_Detector/best_ckpt_0_FP16.json" \
    "$DEPLOY/EGAT/EGAT_BDM_P3/Config/EGAT_Row_Detector/best_ckpt_0_FP16.engine" \
    "$DEPLOY/EGAT/EGAT_BDM_P3/Database" \
    "$DEPLOY/EGAT/EGAT_FTP_Upload/Config/config.json" \
    "$TRIGGER_DIR/docker-compose.yml"; do
    [ -e "$path" ] || missing+=("$path: extract deployment.tar (INSTALL.md, step 2)")
done

if [ ${#missing[@]} -gt 0 ]; then
    die "Not ready yet. Fix all of these, then run this script again:" "${missing[@]/#/- }"
fi

# Things that do not stop the installation
gpu_compute=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1 | tr -d ' ')
model_compute=$(sed -nE 's/.*"compute_capability": *"([^"]+)".*/\1/p' \
    "$DEPLOY/EGAT/EGAT_BDM_P3/Config/EGAT_Row_Detector/best_ckpt_0_FP16.json")
if [ -n "$model_compute" ] && [ "$gpu_compute" != "$model_compute" ]; then
    warnings+=("GPU type $gpu_compute, but the models were built for $model_compute. Detection may fail until the .engine files are rebuilt.")
fi
if ! (exec 3<> /dev/tcp/127.0.0.1/22) 2> /dev/null; then
    warnings+=("No SFTP server on port 22: the Right-of-Way upload step will fail (INSTALL.md, part B).")
fi
echo "   OK (CUDA $cuda, GPU type $gpu_compute)"

# ---------------------------------------------------------------------------
step "2/6 Checking and loading the bundled images (takes a few minutes)"
if ! sha256sum --quiet -c SHA256SUMS; then
    die "Some image files are damaged. Copy the bundle folder again."
fi
docker load -i images/drovision.tar
docker load -i images/pipelines.tar

# ---------------------------------------------------------------------------
step "3/6 Pulling the Harbor images that are missing (large)"
# Same rule as set_trt_tag in Airflow's dags/modules/utility.py
trt_tag=$(awk -v v="$cuda" 'BEGIN { print (v >= 12.9) ? "25.06-py3" : (v >= 12.6) ? "24.10-py3" : "23.04-py3" }')
for image in "${HARBOR_IMAGES[@]}" "$TRT_IMAGE_PREFIX-$trt_tag:$TRT_IMAGE_VERSION"; do
    if docker image inspect "$image" > /dev/null 2>&1; then
        echo "   Present: $image"
    elif ! docker pull "$image"; then
        die "Could not pull $image" \
            "- Is the laptop on the company network (or VPN)? Harbor is not on the internet." \
            "- Is the certificate installed? /etc/docker/certs.d/harbor.je.gec.local/ca.crt" \
            "- Logged in? docker login harbor.je.gec.local" \
            "Then run this script again: it continues with the images still missing." \
            "Without Harbor access: INSTALL.md, \"No access to Harbor\"."
    fi
done

# ---------------------------------------------------------------------------
step "4/6 Writing the configuration"
if [ -f config/.env ]; then
    if grep -qE 'your_(password|user)_here' config/.env; then
        die "config/.env still contains placeholders." \
            "Set the values, or delete the file to have it created with new passwords."
    fi
    echo "   Keeping the existing config/.env"
else
    # MySQL keeps the passwords of its first start
    if docker volume inspect "$DB_VOLUME" > /dev/null 2>&1; then
        die "A DroVision database already exists, but config/.env is missing." \
            "Copy config/.env from the previous DroVision folder into $BUNDLE_DIR/config/," \
            "then run this script again."
    fi
    db_password=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
    root_password=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
    (
        umask 077
        sed -e "s|^DB_USER=.*|DB_USER=drovision|" \
            -e "s|^MYSQL_USER=.*|MYSQL_USER=drovision|" \
            -e "s|^DB_PASSWORD=.*|DB_PASSWORD=$db_password|" \
            -e "s|^MYSQL_PASSWORD=.*|MYSQL_PASSWORD=$db_password|" \
            -e "s|^MYSQL_ROOT_PASSWORD=.*|MYSQL_ROOT_PASSWORD=$root_password|" \
            -e "s|^# *SOLAR_PROCESSING_DAG_ID=.*|SOLAR_PROCESSING_DAG_ID=SolarWorkflowPipeline|" \
            .env.example > config/.env
    )
    echo "   Created config/.env with new database passwords"
fi

# The Solar DAG has settings of the machine it was written on
mkdir -p solar/logs
site_dag="$AIRFLOW_DIR/dags/dronet/solar/SolarPreprocessingPipeline.py"
new_dag=$(mktemp)
sed -e "s|^REPO_DIR = .*|REPO_DIR = \"$BUNDLE_DIR/solar\"  # set by install.sh|" \
    -e "s|^RUN_AS = .*|RUN_AS = \"$(id -u):$(id -g)\"  # set by install.sh|" \
    -e "s|^DOCKER_GID = .*|DOCKER_GID = \"$(stat -c %g /var/run/docker.sock)\"  # set by install.sh|" \
    solar/dags/SolarPreprocessingPipeline.py > "$new_dag"
if [ "$(grep -c '# set by install.sh$' "$new_dag")" -ne 3 ]; then
    rm -f "$new_dag"
    die "REPO_DIR, RUN_AS or DOCKER_GID not found in solar/dags/SolarPreprocessingPipeline.py."
fi
cp "$new_dag" "$site_dag"
chmod 644 "$site_dag"
rm -f "$new_dag"
echo "   Solar DAG set up for this laptop"

for dir in "$DATA" "$DATA/solar" "$DATA/EGAT" "$DATA/EGAT/inspections" \
    "$DATA"/EGAT/inspections/{row,pylon,pylon_database,solar,output} \
    "$DATA/EGAT/inspections/output/row"; do
    [ -d "$dir" ] || sudo install -d -o "$(id -u)" -g "$(id -g)" "$dir"
done
echo "   Data folders ready in $DATA"

# ---------------------------------------------------------------------------
step "5/6 Starting Airflow, the Right-of-Way trigger and DroVision"
# Airflow's compose file mounts /data as "shared", which WSL may not allow
if [ "$(findmnt -no PROPAGATION /)" != "shared" ]; then
    sudo mount --make-rshared /
fi
export USER="${USER:-$(id -un)}"   # used in Airflow's compose file
docker compose -f "$AIRFLOW_DIR/docker-compose.yml" up -d --no-build

env_value() { grep -E "^$1=" config/.env | tail -1 | cut -d= -f2-; }
airflow_user=$(env_value AIRFLOW_API_USER || true)
airflow_password=$(env_value AIRFLOW_API_PASSWORD || true)
airflow_login="${airflow_user:-airflow}:${airflow_password:-airflow}"

echo "⏳ Waiting for Airflow (the first start takes a few minutes)..."
for _ in $(seq 1 60); do
    curl -fs -m 5 "$AIRFLOW_HOST_URL/health" > /dev/null && break
    sleep 5
done
curl -fs -m 5 "$AIRFLOW_HOST_URL/health" > /dev/null \
    || die "Airflow does not answer at $AIRFLOW_HOST_URL." \
        "Check: docker compose -f $AIRFLOW_DIR/docker-compose.yml logs --tail 50"

# New DAGs start paused, and a paused DAG never runs
for dag in "${DAGS[@]}"; do
    unpaused=false
    for _ in $(seq 1 40); do
        if curl -fs -m 10 -u "$airflow_login" -X PATCH -H 'Content-Type: application/json' \
            -d '{"is_paused": false}' "$AIRFLOW_HOST_URL/api/v1/dags/$dag" > /dev/null; then
            unpaused=true
            break
        fi
        sleep 5
    done
    [ "$unpaused" = true ] \
        || die "Airflow did not enable the DAG $dag." \
            "Open $AIRFLOW_HOST_URL and look for an import error at the top of the page." \
            "If the Airflow login was changed, set AIRFLOW_API_USER and AIRFLOW_API_PASSWORD in config/.env."
    echo "   Enabled: $dag"
done

docker compose -f "$TRIGGER_DIR/docker-compose.yml" up -d
./scripts/deploy.sh start

# ---------------------------------------------------------------------------
step "6/6 Checking DroVision"
healthy=0
for _ in $(seq 1 40); do
    healthy=$(docker compose ps --format '{{.Health}}' | grep -c '^healthy$' || true)
    [ "$healthy" -eq 3 ] && break
    sleep 5
done
docker compose ps
if [ "$healthy" -ne 3 ] || ! curl -fsS http://localhost:8000/health > /dev/null; then
    die "DroVision is not healthy." "Check: docker compose logs --tail 50"
fi
if [ "$(docker inspect -f '{{.State.Running}}' egatbdmtrigger 2> /dev/null)" != "true" ]; then
    die "The Right-of-Way trigger is not running." "Check: docker logs egatbdmtrigger"
fi

echo ""
echo "✅ Installed: Airflow, the trigger and DroVision are running."
echo "   DroVision: http://localhost:8501   Airflow: $AIRFLOW_HOST_URL"
for warning in "${warnings[@]}"; do
    echo "⚠️  $warning"
done
echo ""
echo "Last step: submit one Solar and one Right-of-Way test report (INSTALL.md, step 6)."
