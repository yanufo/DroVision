#!/bin/bash
# Deploy script for Drovision

set -e
cd "$(dirname "$0")/.."

echo "🚀 Drovision Deployment Script"
echo "=============================="
echo ""

# Parse arguments
ACTION=""
REBUILD=false

while [[ $# -gt 0 ]]; do
    case $1 in
        start|dev|stop|restart|logs|build)
            ACTION=$1
            shift
            ;;
        --rebuild)
            REBUILD=true
            shift
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 {start|dev|stop|restart|logs|build} [--rebuild]"
            exit 1
            ;;
    esac
done

# The Docker networks the stack joins
check_networks() {
    # Shared with Airflow, so it is not managed by docker compose
    docker network inspect airflow-network > /dev/null 2>&1 \
        || docker network create airflow-network
    # Airflow's own network. Its docker compose project creates it, so it is
    # never created here.
    AIRFLOW_NETWORK_NAME="${AIRFLOW_NETWORK:-$(grep -s '^AIRFLOW_NETWORK=' .env | cut -d= -f2-)}"
    AIRFLOW_NETWORK_NAME="${AIRFLOW_NETWORK_NAME:-airflow_default}"
    if ! docker network inspect "$AIRFLOW_NETWORK_NAME" > /dev/null 2>&1; then
        echo "❌ Error: Docker network '$AIRFLOW_NETWORK_NAME' not found."
        echo "   Start Airflow first, or set AIRFLOW_NETWORK to the name of its network"
        echo "   (see: docker network ls)."
        exit 1
    fi
}

# Check required files
check_requirements() {
    if [ ! -f "config/.env" ]; then
        echo "❌ Error: config/.env file not found!"
        echo "   Please create config/.env from .env.example first."
        exit 1
    fi
    
    if [ ! -f "docker-compose.yml" ]; then
        echo "❌ Error: docker-compose.yml not found!"
        exit 1
    fi
}

case $ACTION in
    start)
        check_requirements
        
        echo "📋 Checking configuration..."
        if grep -q "your_password_here" config/.env 2>/dev/null; then
            echo "⚠️  Warning: config/.env contains placeholder values"
            echo "   The application may not connect to database properly."
            echo ""
        fi
        
        echo "🚀 Starting application..."
        if [ "$REBUILD" = true ]; then
            ./scripts/build.sh
        fi
        check_networks
        docker compose up -d

        echo ""
        echo "✅ Application started!"
        echo "   Access at: http://localhost:8501"
        echo "   API at:    http://localhost:8000"
        echo "   View logs: docker compose logs -f"
        echo ""
        ;;

    dev)
        check_requirements
        check_networks

        echo "🧪 Starting in development mode (source mounted, reload on save)..."
        # --build: dependencies are only reinstalled when requirements.txt or
        # the Dockerfile changed; otherwise Docker's cache makes this quick.
        # The image is built uncompiled: run build.sh --release before export.
        docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

        echo ""
        echo "✅ Development mode started!"
        echo "   Access at: http://localhost:8501"
        echo "   API at:    http://localhost:8000"
        echo "   Code changes apply on save. Back to normal: $0 start"
        echo ""
        ;;

    stop)
        echo "🛑 Stopping application..."
        docker compose down
        echo "✅ Application stopped!"
        echo ""
        ;;
        
    restart)
        echo "🔄 Restarting application..."
        docker compose restart
        echo "✅ Application restarted!"
        echo ""
        ;;
        
    logs)
        echo "📋 Showing logs (press Ctrl+C to exit)..."
        docker compose logs -f
        ;;
        
    build)
        echo "🔨 Building application..."
        ./scripts/build.sh
        ;;
        
    *)
        echo "Usage: $0 {start|dev|stop|restart|logs|build} [--rebuild]"
        echo ""
        echo "Options:"
        echo "  start       Start the application"
        echo "  dev         Start with the source mounted and reload on save (development)"
        echo "  stop        Stop the application"
        echo "  restart     Restart the application"
        echo "  logs        Show application logs"
        echo "  build       Build the Docker image"
        echo ""
        echo "Flags:"
        echo "  --rebuild   Rebuild image before starting"
        echo ""
        exit 1
        ;;
esac
