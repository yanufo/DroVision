#!/bin/bash
# Build script for Drovision
#
#   ./scripts/build.sh            development image: plain .py modules, fast
#   ./scripts/build.sh --release  release image for export: modules compiled with Nuitka, slow

set -e
cd "$(dirname "$0")/.."

COMPILE=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --release)
            COMPILE=true
            shift
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 [--release]"
            exit 1
            ;;
    esac
done

echo "🔨 Drovision Build Script"
echo "========================"
echo ""

# Check if .env exists
if [ ! -f "config/.env" ]; then
    echo "⚠️  config/.env file not found!"
    echo "   Creating from .env.example..."
    cp .env.example config/.env
    echo "   Please edit config/.env with your configuration before building."
    echo ""
    exit 1
fi

# Check if .env contains placeholder values
if grep -q "your_password_here" config/.env; then
    echo "⚠️  config/.env file contains placeholder values!"
    echo "   Please edit config/.env with actual credentials before building."
    echo ""
    exit 1
fi

echo "📋 Configuration check passed!"
echo ""

# Build the image
if [ "$COMPILE" = true ]; then
    echo "🐳 Building release Docker image (compiling with Nuitka, this takes a while)..."
else
    echo "🐳 Building development Docker image (not compiled; use --release for export)..."
fi
docker compose build --build-arg COMPILE="$COMPILE"

echo ""
if [ "$COMPILE" = true ]; then
    echo "✅ Build complete! Release image (compiled), ready for docker save."
else
    echo "✅ Build complete! Development image (NOT compiled, do not export)."
fi
echo ""
echo "To start the application (also creates the Docker networks it needs):"
echo "  ./scripts/deploy.sh start"
echo ""
echo "To view logs:"
echo "  docker compose logs -f"
echo ""