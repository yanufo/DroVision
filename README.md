# DroVision - Drone Inspection System

Submits drone inspections to the processing pipelines and shows their reports.
Two inspection types are supported: **Right-of-Way** and **Solar Panel**.

- [docs/architecture.md](docs/architecture.md): layers, workflows, status tracking, database, adding an inspection type
- [docs/api.md](docs/api.md): the HTTP API, for frontend developers

## Project Structure

```
├── frontend/                    # Streamlit UI, a client of the HTTP API
│   ├── app.py                   # Entrypoint and navigation
│   ├── api_client.py            # The only code that talks to the backend
│   ├── paths.py                 # Asset folders
│   ├── pages/                   # One file per page
│   ├── components/              # Upload forms, tables, filters, dialogs, 3D viewer
│   └── assets/                  # Images and 3D models
├── backend/
│   ├── api/                     # FastAPI app, endpoints and schemas (HTTP only)
│   ├── row_service.py           # Right-of-Way operations
│   ├── solar_service.py         # Solar operations
│   ├── reference_service.py     # Drone models, upload limits, disk space estimate
│   ├── notification_service.py  # Notifications under the bell
│   ├── upload_rules.py          # The rules for fields and files
│   ├── validation.py            # Rules that need the database (drone models)
│   ├── status_sync.py           # Thread that runs both status syncs
│   ├── solar_status_sync.py     # Follows Solar runs in Airflow
│   ├── row_status_sync.py       # Follows Right-of-Way runs in Airflow
│   ├── failure_messages.py      # Explains failed runs to users
│   ├── storage.py               # Reads and writes inspection files
│   ├── image_gps.py             # GPS positions of uploaded images
│   ├── airflow.py               # Airflow API client
│   ├── config.py                # Settings
│   └── errors.py                # Errors with user-facing messages
├── database/                    # Connection, queries and migrations (the schema)
├── docs/
├── tests/
├── config/                      # config.yml and .env (.env is not committed)
├── scripts/                     # build.sh, deploy.sh and mock_airflow.py
├── .streamlit/config.toml       # Streamlit settings (maxUploadSize: largest single file)
├── .env.example                 # Template for config/.env
├── requirements.txt             # Runtime dependencies (pinned)
├── requirements-dev.txt         # Test tools
├── Dockerfile
├── docker-compose.yml
└── docker-compose.dev.yml       # development only: source mounted, reload on save
```

## Development (Ubuntu)

```bash
cp .env.example config/.env      # first time only, then edit the passwords
./scripts/deploy.sh dev
```

Open `http://localhost:8501`.

`deploy.sh dev` mounts `frontend/`, `.streamlit/`, `backend/` and `database/`
into the containers: Streamlit reruns and the API restarts when a file is saved,
so code changes apply without restarting anything. Each `deploy.sh dev` also
runs a build: it reinstalls the dependencies only after a change to
`requirements.txt` or the `Dockerfile`; otherwise Docker's cache makes it quick.
`./scripts/deploy.sh start` goes back to running the code inside the image.

`./scripts/deploy.sh` commands:

| Command | Does |
|---|---|
| `start [--rebuild]` | Start the stack from the image (`--rebuild`: build it first) |
| `dev` | Start with the source mounted, reload on save |
| `stop` / `restart` | `docker compose down` / `restart` |
| `logs` | Follow the logs of all containers |
| `build` | Same as `./scripts/build.sh` |

`start` and `dev` also create the `airflow-network` Docker network if it is
missing and stop if Airflow's network is missing (see [Reaching Airflow](#reaching-airflow)).
A plain `docker compose up -d` needs both networks to exist already.

`./scripts/build.sh` builds a development image: the modules stay plain `.py`
files, so the build is quick. Only images for export are compiled with Nuitka
(`./scripts/build.sh --release`, see Deployment).

To run without Docker, with a reachable MySQL and the `/data` folders in place:

```bash
pip install -r requirements.txt
uvicorn backend.api.main:app --port 8000
PYTHONPATH=. streamlit run frontend/app.py      # in a second terminal
```

In `config/.env`, `DB_HOST=drovision-mysql` only resolves inside Docker. To
use the stack's MySQL from the host, set `DB_HOST=127.0.0.1` and `DB_PORT=3307`
(published on this machine only). The UI expects the API at
`http://localhost:8000`; set `API_URL` to change that. The 3D drone viewer on
the home page loads Three.js from a CDN, so it needs internet access.

## Testing

Install the test tools with `pip install -r requirements-dev.txt`, then run
`python -m pytest` from the repository root. It needs no database or Airflow.

The database tests are skipped unless they get a **throwaway** MySQL server,
because they delete `drovision_db`:

```bash
docker run -d --name test-mysql -p 3399:3306 -e MYSQL_ROOT_PASSWORD=test -e MYSQL_DATABASE=drovision_db mysql:8.0
TEST_DB_HOST=127.0.0.1 TEST_DB_PORT=3399 TEST_DB_PASSWORD=test python -m pytest
docker rm -fv test-mysql
```

`tests/test_solar_handover.py` checks the [Solar handover](docs/architecture.md#solar-handover)
against the Solar pipeline's own input checks: every upload the backend accepts
must pass them. It imports the pipeline from a checkout at `SOLAR_PIPELINE_DIR`,
or `../Solar` next to this repository, and is skipped without one. Run it after
changing `backend/upload_rules.py`.

### Without the external pipelines

**Solar:** `scripts/mock_airflow.py` plays Airflow and both Solar DAGs. Use the
same folder as `directories.solar`:

```bash
python3 scripts/mock_airflow.py --solar-dir /data/solar --port 8082
```

Set these for the API, then submit a report in the UI. It completes in about a minute.

```
AIRFLOW_URL=http://localhost:8082
SOLAR_PROCESSING_DAG_ID=MockSolarProcessing
```

If the API runs in Docker, `localhost` is the container. Use an address of the
host there. A report name containing `failfirst` or `failsecond` fails once, so
that "Try again" can be tested.

**Right-of-Way:** submit a report, put an `.mp4` and `.html` with its filename in
`directories.output`, and set its `status` to `Completed` in the `inspection_reports` table.

## Deployment (Windows with WSL2 and Docker Engine)

1. On Ubuntu, build the release image (compiled with Nuitka, this takes a
   while), check that it is compiled, and save the images:
   ```bash
   ./scripts/build.sh --release
   docker image inspect -f '{{ index .Config.Labels "drovision.compiled" }}' drovision-drovision-app   # must print true
   docker save drovision-drovision-app drovision-mysql -o drovision.tar
   ```
   A plain `./scripts/build.sh` image is not compiled and contains the source
   code: do not export it. `deploy.sh dev` and `start --rebuild` also build an
   uncompiled image under the same name, so build with `--release` right
   before exporting.

2. Copy these into one folder inside the WSL filesystem, for example
   `~/drovision` (from Windows: `\\wsl$\Ubuntu\home\<user>\drovision`, not a
   folder under `/mnt/c`):
   `drovision.tar`, `docker-compose.yml`, `config/config.yml`, `scripts/deploy.sh`,
   `scripts/build.sh` and `.env.example`. Do not copy `docker-compose.dev.yml` or
   any source code. On a new laptop, create `config/.env` there with new
   passwords instead of copying the development one.

3. In the WSL terminal, in that folder:
   ```bash
   docker load -i drovision.tar
   ./scripts/deploy.sh start
   ```

Database changes are applied when the API starts. Back up the database before an
update:

```bash
docker exec drovision-mysql sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -u root drovision_db' > backup.sql
```

The UI is at `http://localhost:8501`. The API is at `http://localhost:8000`, only
on the same machine because it has no authentication.

### New Windows laptop (first time)

Do this once, before steps 2 and 3 above.

1. **WSL2 with Ubuntu.** In an administrator PowerShell, run
   `wsl --install -d Ubuntu`, then restart Windows.

2. **systemd in WSL**, so that Docker starts with WSL and the containers come
   back (`restart: unless-stopped`). In Ubuntu:
   ```bash
   printf '[boot]\nsystemd=true\n' | sudo tee /etc/wsl.conf
   ```
   then run `wsl --shutdown` in PowerShell and open Ubuntu again.

3. **Docker Engine inside WSL** (not Docker Desktop). Install `docker-ce`,
   `docker-ce-cli`, `containerd.io` and `docker-compose-plugin` from Docker's
   apt repository (docs.docker.com/engine/install/ubuntu), then:
   ```bash
   sudo usermod -aG docker $USER    # then close and reopen the terminal
   docker compose version
   ```

4. **Airflow and the pipelines** must be installed and running first: their
   compose project creates the network the API joins (see [Reaching Airflow](#reaching-airflow)).

5. **Data folders** from `config/config.yml`, writable by Airflow:
   ```bash
   sudo mkdir -p /data/EGAT/inspections/row /data/EGAT/inspections/output/row /data/solar
   sudo chown -R $USER: /data
   ```

6. **Free disk space on Windows** (recommended): uncomment
   `- /mnt/c:/host/c:ro` in `docker-compose.yml` and `host_drive: "/host/c"`
   in `config/config.yml`.

7. **After copying the files** (step 2 above), in `~/drovision`:
   ```bash
   chmod +x scripts/*.sh                          # copying from Windows drops this
   sed -i 's/\r$//' scripts/*.sh config/config.yml docker-compose.yml   # Windows line endings, if any
   mkdir -p config && cp .env.example config/.env # then set every password
   ```
   `DB_USER`/`DB_PASSWORD`/`DB_NAME` must equal `MYSQL_USER`/`MYSQL_PASSWORD`/`MYSQL_DATABASE`.
   Also set the `AIRFLOW_*` credentials and `SOLAR_PROCESSING_DAG_ID`.

8. **Check the installation** after `./scripts/deploy.sh start`:
   - `docker compose ps`: all three containers are `healthy`
   - `curl http://localhost:8000/health` answers
   - `http://localhost:8501` opens in the Windows browser
   - a small test report reaches Airflow and its status changes in the UI

   The 3D viewer on the home page needs internet access (Three.js from a CDN).

## Configuration

### Environment Variables (.env)

Copy `.env.example` to `config/.env` and update:

- `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` - Database connection, read by `database/connection.py`
- `DB_PORT` - Database port (default 3306; inside Docker always 3306)
- `MYSQL_ROOT_PASSWORD`, `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD` - MySQL container setup. `DB_USER`/`DB_PASSWORD`/`DB_NAME` must equal `MYSQL_USER`/`MYSQL_PASSWORD`/`MYSQL_DATABASE`
- `AIRFLOW_URL`, `AIRFLOW_API_USER`, `AIRFLOW_API_PASSWORD` - Airflow 2 REST API. Must be reachable from the API container
- `SOLAR_PREPROCESSING_DAG_ID` - The Solar DAG to trigger (default `SolarPreprocessingPipeline`)
- `SOLAR_PROCESSING_DAG_ID` - The Solar DAG that follows it. Set it, so that its failures are noticed at once
- `SOLAR_TIMEOUT_HOURS` - Give up waiting for the second DAG's report (default 24)
- `STATUS_SYNC_SECONDS` - How often Solar and Right-of-Way runs are checked (default 15)
- `ROW_DAG_ID` - The Right-of-Way DAG (default `EGATWorkflowPipeline`)
- `ROW_START_TIMEOUT_MINUTES` - A Right-of-Way report fails if no Airflow run appears for it in this time (default 60)

Only the API container gets `config/.env` (plus the MySQL container, for the
`MYSQL_*` values). The UI container only needs `API_URL`, which
`docker-compose.yml` sets.

### Application Config (config/config.yml)

- `directories.input` - Where Right-of-Way uploads are saved for Airflow
- `directories.output` - Where Airflow writes finished Right-of-Way reports
- `directories.solar` - One folder per Solar report. Airflow needs write access
- `solar_layout` - Folder names inside a Solar report, and the pattern of the HTML report
- `storage.*` - Free disk space estimate (`*_factor`, `margin_gb`), the most a Solar folder may hold (`solar_max_folder_gb`), the radius for the Solar location warning (`solar_location_radius_m`) and, on WSL2, the Windows drive to measure (`host_drive`)
- `failure_messages` - What users are told when a pipeline task fails, by DAG and task ID (see [architecture](docs/architecture.md#failure-messages))

Sections other than `directories.output` may be left out: older `config.yml`
files keep working with the defaults in `backend/config.py`.

The largest single file Streamlit accepts is `maxUploadSize` (MB) in
`.streamlit/config.toml`; it is part of the image.

Docker mounts `/data` and `/home` into the API container. Other locations need a
volume in `docker-compose.yml`.

### Reaching Airflow

The API container joins Airflow's own Docker network, so `airflow-webserver`
resolves there. **Start Airflow before drovision**: its docker compose project
creates that network, and `deploy.sh start` stops if the network is missing.

The network is `airflow_default` when Airflow's compose project is called
`airflow` (see `docker network ls`). For another name, set `AIRFLOW_NETWORK`
in the shell or in a `.env` file next to `docker-compose.yml`. It is not read
from `config/.env`. If Airflow's webserver service has another name, set
`AIRFLOW_URL` in `config/.env` as well.

After changing the network, run `deploy.sh start` (or `docker compose up -d`).
`deploy.sh restart` keeps the old network settings.

All three containers also join `airflow-network`, which is not managed by
docker compose; `deploy.sh start` and `dev` create it if it is missing.

MySQL is published on `127.0.0.1:3307`, for database tools on this machine
only. The API reaches it through the Docker network.

## Tech Stack

- **Frontend**: Streamlit
- **Backend**: Python 3.12, FastAPI
- **Database**: MySQL 8.0
- **Compilation**: Nuitka (release images only, for source code protection)
- **Deployment**: Docker & Docker Compose

## License

Proprietary - All rights reserved
