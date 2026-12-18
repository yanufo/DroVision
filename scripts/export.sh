#!/bin/bash
# Export DroVision and the Solar preprocessing for a site laptop into ./export
#
#   ./scripts/export.sh
#
# Then copy the export folder to the laptop and follow its INSTALL.md.
# It contains config/.env with the database passwords: keep it safe.

set -e
cd "$(dirname "$0")/.."

SOLAR_DIR="${SOLAR_DIR:-../Solar}"
OUT=export
IMAGES=(drovision-drovision-app drovision-mysql meiji-solar-preprocess)

./scripts/build.sh --release
docker build -t meiji-solar-preprocess "$SOLAR_DIR"

if [ "$(docker image inspect -f '{{ index .Config.Labels "drovision.compiled" }}' drovision-drovision-app)" != "true" ]; then
    echo "❌ drovision-drovision-app is not compiled. Not exporting it."
    exit 1
fi

# The ODX version used here. It is public, so the laptop pulls it.
odx=$(docker image inspect -f '{{ index .RepoDigests 0 }}' webodm/odx:gpu)

rm -rf "$OUT"
mkdir -p "$OUT/config" "$OUT/solar/config" "$OUT/solar/logs"
cp docker-compose.yml "$OUT/"
cp -r scripts/windows_launcher "$OUT/"
cp config/config.yml config/.env "$OUT/config/"
cp "$SOLAR_DIR/config/config.yaml" "$OUT/solar/config/"
cp "$SOLAR_DIR/dags/SolarPreprocessingPipeline.py" "$OUT/solar/"
sed "s|@ODX_IMAGE@|$odx|" docs/install.md > "$OUT/INSTALL.md"

echo "💾 Saving the images..."
docker save "${IMAGES[@]}" -o "$OUT/images.tar"

echo "✅ Ready: $PWD/$OUT ($(du -sh "$OUT" | cut -f1)). Next: INSTALL.md in that folder."
