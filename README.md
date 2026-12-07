# DroVision - Drone Inspection System

A Streamlit-based application for managing drone inspection reports.

## Project Structure

```
├── frontend/            # Streamlit UI
│   ├── app.py           # Entrypoint and navigation
│   ├── pages/           # One file per page
│   ├── components/      # Upload form, report table, filters, dialogs, 3D viewers
│   └── assets/          # Images and 3D models
├── backend/             # Business logic, no UI code
│   ├── report_service.py  # Public interface: list, create, delete, files
│   ├── storage.py       # Reads and writes inspection files
│   ├── airflow.py       # Airflow API client
│   ├── config.py        # Settings
│   └── errors.py        # Errors with user-facing messages
├── database/            # MySQL schema, connection and queries
├── tests/
├── config/              # config.yml and .env (.env is not committed)
├── scripts/             # build.sh and deploy.sh
├── Dockerfile
└── docker-compose.yml
```

### Layers

Dependencies go one way: **frontend → backend → database**.

- `frontend` calls `backend.report_service`. It never runs SQL, touches inspection files or calls Airflow.
- `backend` never imports Streamlit.
- `database` imports neither of the others.

`tests/test_layers.py` enforces this. New API endpoints should live outside
`frontend` (for example in `backend/api/`) and call the same
`backend.report_service` functions as the UI.

## Quick Start

### Development

```bash
# Build and start
./scripts/build.sh
./scripts/deploy.sh start

# Or use docker-compose directly
docker-compose up --build -d
```

To run without Docker, with a reachable MySQL and the `/data` folders in place:

```bash
pip install -r requirements.txt
PYTHONPATH=. streamlit run frontend/app.py
```

Run the tests with `python -m pytest` from the repository root.

### Production Deployment

1. Copy deployment package to target machine:
   ```bash
   docker save drovision-drovision-app -o drovision-app.tar
   scp drovision-app.tar user@target:/opt/drovision/
   scp config/ user@target:/opt/drovision/
   scp docker-compose.yml user@target:/opt/drovision/
   ```

2. On target machine:
   ```bash
   docker load -i drovision-app.tar
   cd /opt/drovision
   ./scripts/deploy.sh start
   ```

## Configuration

### Environment Variables (.env)

Copy `.env.example` to `config/.env` and update:

- `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` - Database connection
- `DB_PORT` - Database port (default 3306)
- `MYSQL_ROOT_PASSWORD`, `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD` - MySQL container setup
- `AIRFLOW_URL`, `AIRFLOW_API_USER`, `AIRFLOW_API_PASSWORD` - Airflow integration (optional)

### Application Config (config/config.yml)

- `directories.input` - Where uploads are saved for Airflow
- `directories.output` - Where Airflow writes finished reports

## Tech Stack

- **Frontend**: Streamlit
- **Backend**: Python 3.12
- **Database**: MySQL 8.0
- **Compilation**: Nuitka (for source code protection)
- **Deployment**: Docker & Docker Compose

## License

Proprietary - All rights reserved
