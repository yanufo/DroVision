# Architecture

```
Streamlit (frontend/) ──HTTP──> FastAPI (backend/) ──> MySQL (database/)
                                     │
                                     ├──> /data        files shared with Airflow
                                     └──> Airflow API  start, check and stop runs
```

- **Frontend**: collects input and shows results. It only uses `frontend/api_client.py`, so another frontend can replace it without backend changes. The Streamlit app is a prototype.
- **Backend**: validation, files, database, pipeline triggering and status tracking.
- **Airflow DAGs**: all preprocessing, AI and report generation. They live outside this repository.

## Layers

| Layer | Modules | Responsibility |
|---|---|---|
| UI | `frontend/` | Pages, forms, tables. Talks to the backend only through `frontend/api_client.py` |
| HTTP | `backend/api/` | Endpoints and request/response schemas (`schemas.py`, the contract). Translates between HTTP and the services; no logic of its own |
| Services | `row_service.py`, `solar_service.py`, `reference_service.py`, `notification_service.py` | What an endpoint does: check, store, trigger, delete |
| Rules | `upload_rules.py`, `validation.py` | `upload_rules.py`: every rule decided from the request alone. `validation.py`: the rules that need the database's drone model list |
| Status tracking | `status_sync.py`, `solar_status_sync.py`, `row_status_sync.py`, `failure_messages.py` | A thread in the API process that follows the runs in Airflow (see the workflows below) |
| Infrastructure | `storage.py`, `image_gps.py`, `airflow.py`, `config.py`, `errors.py` | Files on disk (all paths are built in `storage.py`), GPS positions read from uploaded images, the Airflow REST client (the only user of `requests`; its failures become `PipelineError`), settings, error types |
| Database | `database/` | Connection, migrations and one query module per table group. Reads its own `DB_*` settings, because it may not import the backend |

`tests/test_layers.py` enforces the import rules: the frontend imports neither the backend nor the database, the backend never imports the frontend or Streamlit, the database imports neither, endpoints never import the database, only `backend/airflow.py` imports `requests`, and `scripts/` stands alone.

### Networking

The API container joins Airflow's Docker network (`AIRFLOW_NETWORK`, default `airflow_default`) and calls `http://airflow-webserver:8080`. Airflow must be started first. All three containers also share `airflow-network`, which `scripts/deploy.sh` creates if it is missing.

## Who checks what

Each rule has one owner.

| Layer | Owns | Rule of thumb |
|---|---|---|
| Frontend | The form, progress and messages. It asks the backend (`/upload-limits` for dataset labels, file types, size limit and field ranges; `/check` for problems) and shows the answers. It knows only the API's vocabulary: dataset keys and statuses | Decides nothing about validity, so a new UI copies no rules ([docs/api.md, "Building a client"](api.md#building-a-client)) |
| Backend | Every rule that needs only the request, file names and sizes (and, on upload, each file's first bytes, to be sure a `.jpg` is a JPEG), the database or the disk: fields, report name, drone model, file types, pairing, counts, sizes, duplicates, report state, completeness. Rules decided from the request alone are in `backend/upload_rules.py`; duplicates, report state and completeness need the database or disk and are checked in the services. All run in `/check`, on upload and on submit | If it can be decided without opening a file, the backend decides it, before anything is sent |
| Pipeline | What is in the files: decoding, ODX, temperatures, AI, the report. Sorting the handed-over folders into the layout it works with | It checks its input again as a guard, in the Airflow log; a folder the backend made never fails those checks |

Two things only warn, and the user may continue: low disk space (`GET /storage`) and Solar folders taken in different places (the Solar check's `warnings`, from the images' GPS positions read by `backend/image_gps.py`). On upload the backend refuses only when the disk would nearly fill.

**Disk space estimate** (`backend/storage.py`): upload size × a factor per dataset (`storage.solar_mapping_factor`, `solar_thermal_factor`, `row_factor` in `config.yml`) + `storage.margin_gb`. An upload is refused (507) only if less than 1 GB would be left after saving it.

### Solar handover

What the backend guarantees when it triggers `SolarPreprocessingPipeline`. The pipeline repository documents the same layout as its input.

```
/data/solar/<report_name>/
├── report_metadata.json   drone_model, UAV_ID, report_name, inspection_site, inspection_datetime
├── mapping/               JPEG
├── thermal/EO/            JPEG
└── thermal/IR/            R-JPEG, numbered like their EO images
```

Files are exactly as uploaded: the folders a user chooses are the folders the pipeline gets. Thermal EO and IR hold the same number of images. The pipeline creates everything else (`mapping/images`, `mapping/metadata`, `thermal/metadata`, `thermal/processed`, `Output`).

Temporarily, the pipeline also passes the AI step a copy of the thermal IR images with gimbal roll and yaw set to 0 (`thermal/processed/ir_gimbal_zeroed`), until the AI modules handle those angles. The uploaded files are not changed, and the handover stays the same.

The rules are written twice, in `backend/upload_rules.py` and in the pipeline's checks. `tests/test_solar_handover.py` keeps them in step: it hands named and randomly generated uploads to the real API and runs the pipeline's own check (`src/check_report.py` of a Solar checkout, `SOLAR_PIPELINE_DIR`, default `../Solar`) on every folder the backend accepted. It also checks that every Solar drone model offered here can be decoded by the pipeline, and that folder names and the base path agree.

### Right-of-Way handover

`<uav>_<YYYY-MM-DD>_<HHMMSS>_<clearance>.mp4` and `.srt` in `directories.input`, then `.dropbox` with the same name. The pipeline image is not in this repository; what it checks inside the files is not known here.

## Right-of-Way workflow

1. The API inserts a report (`inspection_reports` + `row_report_details`) with status `Queued`. The user enters a report name and a drone model; the report name is only displayed. The pipeline still works with the generated filename below, kept in `row_report_details.pipeline_filename`. That filename is unique, so UAV ID, inspection date/time and clearance together are unique.
2. It saves `<uav>_<YYYY-MM-DD>_<HHMMSS>_<clearance>.mp4` and `.srt` in `directories.input`.
3. It creates an empty `.dropbox` file with the same name. **This starts `EGATWorkflowPipeline`** (through a trigger outside this repository), so it always comes last.
4. `backend/row_status_sync.py` follows the run and writes `status`, `pipeline_run_id`, `error_message` and `report_outputs`. The DAG does not touch MySQL.

If saving fails, the row and the files are removed.

### Right-of-Way status

`backend/row_status_sync.py`, run by the status thread (`backend/status_sync.py`) every `STATUS_SYNC_SECONDS` (default 15), checks reports that are `Queued` or `Processing`. The DAG (`ROW_DAG_ID`, default `EGATWorkflowPipeline`) needs no changes.

The application does not start the run, so it finds it in Airflow by `conf.InspectionSubfolder` (`<filename>` or `<filename>.dropbox`). Runs from before the report was created are ignored: they belong to an earlier report with the same name. Once found, its run ID is stored in `pipeline_run_id` and asked for directly.

| Airflow | Report |
|---|---|
| No run yet | `Queued`; `Failed` after `ROW_START_TIMEOUT_MINUTES` (default 60) |
| Run queued (the DAG runs one at a time) / running | `Queued` / `Processing` |
| Run failed, or a stored run no longer exists | `Failed`, with a [failure message](#failure-messages) |
| Run succeeded | `Completed`, and `report_outputs` is written |
| Airflow unreachable | Unchanged; checked again |

`report_outputs` gets `report` = `<output>/<filename>.html`, `video` = `.mp4` and `debug`, the debug video: the first `*.mp4` in the `Debug` folder next to `vp_upload_path` from `<input>/<filename>.json`. That JSON is gone once the run has finished, so the newest `<input>/Logs/*/*/*/Debug/<filename>.mp4` is used instead. If neither exists, the debug path is left empty and looked up again when the video is requested.

Deleting an unfinished report stops its run, looking the run up first if its ID is not stored yet.

## Solar workflow

1. `POST /solar/reports` reserves the name and creates the folder. Status `Uploading`.
2. Images arrive in any number of requests.
3. `submit` compares the file counts, writes `report_metadata.json`, and triggers `SolarPreprocessingPipeline` with `{"conf": {"report_name": "..."}}`.

The folder is laid out as in [Solar handover](#solar-handover); the pipeline adds `Output/` with `Report.html`.

**No duplicate runs:** one atomic `UPDATE` decides which submit wins. The backend chooses the run ID and stores it in `pipeline_run_id` before calling Airflow. If the answer is lost, it looks the run up instead of sending it again.

**Deleting:** possible in any status. A `Queued` or `Processing` report first has its runs stopped: the preprocessing run, and the processing run if `SOLAR_PROCESSING_DAG_ID` finds one. Then the database rows and the whole `/data/solar/<report_name>/` folder are removed. If Airflow cannot be reached, nothing is deleted.

**Permissions:** new folders copy the owner and permissions of `/data/solar`. Airflow must be able to write there, or it cannot create `Output/`.

### Solar status

The pipeline has two DAGs, so success of the first does not mean the report is complete. `backend/solar_status_sync.py`, run by the status thread (`backend/status_sync.py`) every `STATUS_SYNC_SECONDS` (default 15), checks unfinished reports. The DAGs need no changes.

| Airflow | Report |
|---|---|
| First run queued / running / failed | `Queued` / `Processing` / `Failed` (with a [failure message](#failure-messages)) |
| First run unknown 1 minute after the trigger | `Failed` |
| Second run queued or running / failed | `Processing` / `Failed` (with a [failure message](#failure-messages)) |
| Second run succeeded and the HTML report exists | `Completed` |
| Second run succeeded, no HTML report after 5 minutes | `Failed` |
| First run succeeded, no second run found | `Completed` when the HTML report has not changed for 60 seconds; `Failed` if there is none `SOLAR_TIMEOUT_HOURS` after the first run ended |
| Airflow unreachable | Unchanged; checked again |

The second run is found by `conf.report_name` in the DAG named by `SOLAR_PROCESSING_DAG_ID`. Without that setting, or if the conf lacks `report_name`, the "no second run found" rule applies: completion is still detected, but a failure of the second DAG only after the timeout.

HTML reports older than the latest trigger are ignored, so a retry cannot complete with an old report.

## Failure messages

`error_message` is shown to users, so it says what probably went wrong and what to do. When a run fails, `backend/failure_messages.py` asks Airflow which task failed first (`upstream_failed` tasks are only consequences) and looks the message up in `failure_messages` in `config/config.yml`, by DAG ID and task ID:

```yaml
failure_messages:
  default: 'Processing failed at the step "{step}". Try again. If it fails again, contact the administrator.'
  EGATWorkflowPipeline:
    read_srt: "The flight log (.srt) could not be read. Check that it belongs to the video, then upload the report again."
```

A task that is not listed gets `default`, with `{step}` the task ID in words (`generate_report` becomes "Generate report"). If Airflow cannot say which task failed, a generic message is used; the report is marked `Failed` all the same. Messages are cut to 500 characters. Failures the application detects itself (no run started, no HTML report) have fixed messages in the status sync modules.

`config.yml` is mounted into the API container, so a changed message only needs an API restart. It applies to reports that fail afterwards.

## Notifications

A report reaching `Completed` or `Failed` adds a row to `notifications`, in the same transaction as the status change (`database/notification_queries.py`, called from `update_status` in `row_queries` and `solar_queries`). Those updates only change `Queued` and `Processing` reports, so each outcome is notified once. A failed Solar submit is notified too.

The UI shows them under the 🔔 in the sidebar (`frontend/components/notifications.py`), checks every 10 seconds and shows a toast for new ones. There are no user accounts, so read or unread is shared by everyone: "Mark all as read" marks what was listed, not what arrived since.

## Database

The database is `drovision_db` on the `drovision-mysql` container.

| Table | Content |
|---|---|
| `inspection_types` | `row`, `solar` |
| `drone_models` | Drone models by name |
| `inspection_type_drone_models` | Which drone models may be chosen for which inspection type. Right-of-Way: DrN-25. Solar: DJI M4T, DJI M4TD (DrN-25 is not offered for Solar until the pipeline can decode its thermal data) |
| `inspection_reports` | Fields of every report: type, report name (unique per type), UAV ID, drone model, inspection date/time, status, error, run ID, input path |
| `report_outputs` | Output files, one path per kind: `report` (HTML), `video`, `debug`. Solar has only `report` |
| `row_report_details` | Safe clearance distance and the pipeline filename (unique) |
| `solar_report_details` | Inspection site |
| `notifications` | Reports that reached `Completed` or `Failed`, for the bell in the UI. `read_at` is shared by everyone |
| `schema_migrations` | Applied migrations |

A foreign key from `inspection_reports (inspection_type, drone_model_id)` to `inspection_type_drone_models` makes the database refuse a drone model that is not allowed for the type. The services check the same list first, for a readable message. `GET /api/v1/drone-models?inspection_type=` gives the list to the UI.

`created_at`, `updated_at` and `triggered_at` are UTC. `inspection_datetime` is local time as entered.

**Schema changes:** add a numbered file to `database/migrations/`. The API applies new files on startup. Never edit a file that has been released. `001_initial_schema.sql` is the baseline; the MySQL container only creates the empty database.

**Adding a drone model:** a migration that inserts it into `drone_models` and `inspection_type_drone_models`.

## Adding an inspection type

1. A migration that adds the type to `inspection_types`, its allowed drone models, and a `<type>_report_details` table. Outputs go in `report_outputs`.
2. `database/<type>_queries.py` (using `database/report_queries.py`), `backend/<type>_service.py`, and the type's rules in `backend/upload_rules.py`.
3. `backend/api/<type>.py`, registered in `backend/api/main.py`.
4. `backend/<type>_status_sync.py` with a `sync_once()`, added to `SYNCS` in `backend/status_sync.py`.
5. Functions in `frontend/api_client.py` and a page.
