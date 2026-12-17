#!/bin/bash
# Collect everything a site laptop needs into ./deploy_bundle
#
#   ./scripts/bundle.sh                   release build + app and pipeline images
#   ./scripts/bundle.sh --skip-pipelines  keep the existing pipelines.tar (only the app changed)
#
# The bundle holds what comes from this repository and from ../Solar (set
# SOLAR_DIR for another place). The /deployment folders, the Airflow images and
# the Harbor images are separate: docs/site-install.md has every step.

set -e
cd "$(dirname "$0")/.."
source scripts/images.sh

BUNDLE=deploy_bundle
SOLAR_DIR="${SOLAR_DIR:-../Solar}"
SOLAR_FILES=(config/config.yaml dags/SolarPreprocessingPipeline.py)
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

# 1. Every file and image to save must exist, checked before the slow build
for file in "${SOLAR_FILES[@]}"; do
    if [ ! -f "$SOLAR_DIR/$file" ]; then
        echo "❌ $SOLAR_DIR/$file not found. Set SOLAR_DIR to the Solar repository."
        exit 1
    fi
done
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

# 5. Solar: only its settings and DAG. Its code is in the meiji-solar-preprocess image.
mkdir -p "$BUNDLE/solar/logs"
for file in "${SOLAR_FILES[@]}"; do
    mkdir -p "$BUNDLE/solar/$(dirname "$file")"
    cp "$SOLAR_DIR/$file" "$BUNDLE/solar/$file"
done

# 6. Instructions, and what this bundle is
cp docs/site-install.md "$BUNDLE/INSTALL.md"
{
    echo "DroVision deployment bundle"
    echo "Built:    $(date '+%Y-%m-%d %H:%M')"
    echo "Compiled: $compiled"
    for image in "${APP_IMAGES[@]}" "${BUNDLED_IMAGES[@]}"; do
        echo "Image:    $image  $(docker image inspect -f '{{.Id}}' "$image" | cut -c8-19)"
    done
    echo ""
    echo "How to install: see INSTALL.md"
} > "$BUNDLE/BUNDLE.txt"

# 7. Checksums of the image files, so that install.sh can detect a bad copy.
# Only the tars: install.sh fixes Windows line endings in the text files.
echo "🔢 Writing checksums..."
(cd "$BUNDLE" && sha256sum images/*.tar > SHA256SUMS)

echo ""
echo "✅ Bundle ready: $BUNDLE ($(du -sh "$BUNDLE" | cut -f1))"
echo ""
echo "Next: fill the hard disk, part A of $BUNDLE/INSTALL.md"
