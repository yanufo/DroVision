#!/bin/bash
# Collect everything a site laptop needs into ./deploy_bundle
#
#   ./scripts/bundle.sh                   release build + app and pipeline images
#   ./scripts/bundle.sh --skip-pipelines  keep the existing pipelines.tar (only the app changed)
#
# Copy the whole deploy_bundle folder to the site laptop, then run
# ./scripts/install.sh inside it. Harbor images are not bundled: see BUNDLE.txt.

set -e
cd "$(dirname "$0")/.."
source scripts/images.sh

BUNDLE=deploy_bundle
SKIP_PIPELINES=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --skip-pipelines)
            SKIP_PIPELINES=true
            shift
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 [--skip-pipelines]"
            exit 1
            ;;
    esac
done

echo "📦 Drovision Bundle Script"
echo "========================="
echo ""

if [ "$SKIP_PIPELINES" = true ] && [ ! -f "$BUNDLE/images/pipelines.tar" ]; then
    echo "❌ --skip-pipelines given, but $BUNDLE/images/pipelines.tar does not exist."
    echo "   Run without --skip-pipelines first."
    exit 1
fi

# 1. Every image to save must exist, checked before the slow build
if [ "$SKIP_PIPELINES" = false ]; then
    missing=()
    for image in "${BUNDLED_IMAGES[@]}"; do
        docker image inspect "$image" > /dev/null 2>&1 || missing+=("$image")
    done
    if [ ${#missing[@]} -gt 0 ]; then
        echo "❌ These pipeline images are missing on this machine:"
        printf '   %s\n' "${missing[@]}"
        exit 1
    fi
fi

# 2. Enough free disk space: image sizes plus 10% (docker save does not compress)
needed=0
to_measure=()
[ "$SKIP_PIPELINES" = false ] && to_measure+=("${BUNDLED_IMAGES[@]}")
for image in "${APP_IMAGES[@]}" "${to_measure[@]}"; do
    size=$(docker image inspect -f '{{.Size}}' "$image" 2>/dev/null || echo 2000000000)
    needed=$((needed + size))
done
needed=$((needed * 11 / 10))
free=$(df --output=avail -B1 . | tail -1)
if [ "$free" -lt "$needed" ]; then
    echo "❌ Not enough disk space: about $((needed / 1000000000)) GB needed, $((free / 1000000000)) GB free."
    exit 1
fi

# 3. Release (compiled) image
./scripts/build.sh --release

compiled=$(docker image inspect -f '{{ index .Config.Labels "drovision.compiled" }}' drovision-drovision-app)
if [ "$compiled" != "true" ]; then
    echo "❌ drovision-drovision-app is not compiled (drovision.compiled=$compiled). Not bundling it."
    exit 1
fi
echo "🔒 Image is compiled."
echo ""

# 4. Fresh bundle folder; pipelines.tar kept with --skip-pipelines
if [ "$SKIP_PIPELINES" = true ]; then
    mv "$BUNDLE/images/pipelines.tar" ./.pipelines.tar.keep
fi
rm -rf "$BUNDLE"
mkdir -p "$BUNDLE/images" "$BUNDLE/config" "$BUNDLE/scripts"
if [ "$SKIP_PIPELINES" = true ]; then
    mv ./.pipelines.tar.keep "$BUNDLE/images/pipelines.tar"
fi

echo "💾 Saving the DroVision images..."
docker save "${APP_IMAGES[@]}" -o "$BUNDLE/images/drovision.tar"

if [ "$SKIP_PIPELINES" = false ]; then
    echo "💾 Saving the pipeline images (large, this takes a while)..."
    docker save "${BUNDLED_IMAGES[@]}" -o "$BUNDLE/images/pipelines.tar"
else
    echo "⏭️  Keeping the existing pipelines.tar"
fi

cp docker-compose.yml .env.example "$BUNDLE/"
cp config/config.yml "$BUNDLE/config/"
cp scripts/deploy.sh scripts/build.sh scripts/install.sh scripts/images.sh "$BUNDLE/scripts/"
chmod +x "$BUNDLE"/scripts/*.sh

# 5. Notes: what is in the bundle and what the site still needs
{
    echo "DroVision deployment bundle"
    echo "==========================="
    echo "Built:    $(date '+%Y-%m-%d %H:%M')"
    echo "Compiled: $compiled"
    echo ""
    echo "Install: copy this whole folder into the WSL filesystem (e.g. ~/drovision),"
    echo "then run ./scripts/install.sh in it. Airflow must be running first."
    echo ""
    echo "Images in this bundle"
    echo "---------------------"
    for image in "${APP_IMAGES[@]}"; do
        echo "  images/drovision.tar  $image  $(docker image inspect -f '{{.Id}}' "$image" | cut -c8-19)"
    done
    for image in "${BUNDLED_IMAGES[@]}"; do
        echo "  images/pipelines.tar  $image"
    done
    echo ""
    echo "NOT in this bundle: docker pull on the site (Harbor account)"
    echo "------------------------------------------------------------"
    for image in "${HARBOR_IMAGES[@]}"; do
        echo "  [ ] docker pull $image"
    done
    echo "  [ ] ONE of these, by the site GPU's CUDA version (nvidia-smi):"
    for entry in "${TRT_TAGS[@]}"; do
        echo "        docker pull $TRT_IMAGE_PREFIX-${entry%%:*}:$TRT_IMAGE_VERSION   # ${entry#*:}"
    done
    echo ""
    echo "NOT in this bundle: set up on the site separately"
    echo "-------------------------------------------------"
    echo "  [ ] Airflow and its compose project (creates the network the API joins)"
    echo "  [ ] DAG files in Airflow's dags/ folder, including dags/modules/"
    echo "  [ ] /deployment/EGAT/EGAT_BDM_P3/{Config,Database}"
    echo "  [ ] /deployment/EGAT/EGAT_FTP_Upload/Config"
    echo "  [ ] /deployment/solar/models"
    echo "  [ ] Solar repository config/ and logs/ at REPO_DIR (SolarPreprocessingPipeline.py)"
    echo "  [ ] config/.env with new passwords (install.sh creates it from .env.example)"
} > "$BUNDLE/BUNDLE.txt"

# 6. Checksums of the image files, so that install.sh can detect a bad copy.
# Only the tars: install.sh fixes Windows line endings in the text files.
echo "🔢 Writing checksums..."
(cd "$BUNDLE" && sha256sum images/*.tar > SHA256SUMS)

echo ""
echo "✅ Bundle ready: $BUNDLE ($(du -sh "$BUNDLE" | cut -f1))"
echo ""
echo "Next:"
echo "  1. Copy the whole $BUNDLE folder to the hard disk"
echo "  2. On the site laptop, copy it into WSL (e.g. ~/drovision) and run ./scripts/install.sh"
echo "  3. Pull the Harbor images listed in $BUNDLE/BUNDLE.txt"
echo ""
