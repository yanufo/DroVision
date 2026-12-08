# Architecture

```
Streamlit (frontend/) ──HTTP──> FastAPI (backend/) ──> MySQL (database/)
                                     │
                                     ├──> /data        files shared with Airflow
                                     └──> Airflow API  start, check and stop runs
```

- **Frontend**: collects input and shows results. It only uses `frontend/api_client.py`, so another frontend can replace it without backend changes.
- **Backend**: validation, files, database, pipeline triggering and status tracking.
- **Airflow DAGs**: all preprocessing, AI and report generation. They live outside this repository.
- **Networking**: the API container joins Airflow's Docker network (`AIRFLOW_NETWORK`, default `airflow_default`) and calls `http://airflow-webserver:8080`. Airflow must be started first.

`tests/test_layers.py` fails if the frontend imports the backend, or the backend imports Streamlit.

## Right-of-Way workflow

1. The API inserts a row in `reports` with status `Queued`.
2. It saves `<uav>_<YYYY-MM-DD>_<HHMMSS>_<clearance>.mp4` and `.srt` in `directories.input`.
3. It creates an empty `.dropbox` file with the same name. **This starts `EGATWorkflowPipeline`** (through a trigger outside this repository), so it always comes last.
4. `backend/status_sync.py` follows the run and writes `status`, `dag_run_id` and `report_files`. The DAG does not touch MySQL.

If saving fails, the row and the files are removed.

### Right-of-Way status

The same thread as for Solar (`backend/row_status_sync.py`, every `STATUS_SYNC_SECONDS`) checks reports that are `Queued` or `Processing`. The DAG needs no changes.

The application does not start the run, so it finds it in Airflow by `conf.InspectionSubfolder` (`<filename>` or `<filename>.dropbox`). Runs from before the report was created are ignored: they belong to an earlier report with the same name. Once found, the `dag_run_id` is stored and asked for directly.

| Airflow | Report |
|---|---|
| No run yet | `Queued`; `Failed` after `ROW_START_TIMEOUT_MINUTES` (default 60) |
| Run queued (the DAG runs one at a time) / running | `Queued` / `Processing` |
| Run failed, or a stored run no longer exists | `Failed` |
| Run succeeded | `Completed`, and `report_files` is written |
| Airflow unreachable | Unchanged; checked again |

`report_files` gets `<output>/<filename>.html` and `.mp4`, and the debug video: the first `*.mp4` in the `Debug` folder next to `vp_upload_path` from `<input>/<filename>.json`. That JSON is gone once the run has finished, so the newest `<input>/Logs/*/*/*/Debug/<filename>.mp4` is used instead. If neither exists, the debug path is left empty and looked up again when the video is requested.

Deleting an unfinished report stops its run, looking the run up first if its ID is not stored yet.

## Solar workflow

1. `POST /solar/reports` reserves the name and creates the folder. Status `Uploading`.
2. Images arrive in any number of requests.
3. `submit` compares the file counts, writes `report_metadata.json`, and triggers `SolarPreprocessingPipeline` with `{"conf": {"report_name": "..."}}`.

```
/data/solar/<report_name>/
├── report_metadata.json
├── mapping/
├── thermal/EO/
├── thermal/IR/
└── Outputs/            created by the pipeline
```

**No duplicate runs:** one atomic `UPDATE` decides which submit wins. The backend chooses the `dag_run_id` and stores it before calling Airflow. If the answer is lost, it looks the run up instead of sending it again.

**Permissions:** new folders copy the owner and permissions of `/data/solar`. Airflow must be able to write there, or it cannot create `Outputs/`.

### Solar status

The pipeline has two DAGs, so success of the first does not mean the report is complete. A thread in the API process (`backend/status_sync.py`) checks unfinished reports every 15 seconds. The DAGs need no changes.

| Airflow | Report |
|---|---|
| First run queued / running / failed | `Queued` / `Processing` / `Failed` |
| First run unknown 1 minute after the trigger | `Failed` |
| Second run queued or running / failed | `Processing` / `Failed` |
| Second run succeeded and the HTML report exists | `Completed` |
| Second run succeeded, no HTML report after 5 minutes | `Failed` |
| First run succeeded, no second run found | `Completed` when the HTML report has not changed for 60 seconds; `Failed` if there is none `SOLAR_TIMEOUT_HOURS` after the first run ended |
| Airflow unreachable | Unchanged; checked again |

The second run is found by `conf.report_name` in the DAG named by `SOLAR_PROCESSING_DAG_ID`. Without that setting, or if the conf lacks `report_name`, the "no second run found" rule applies: completion is still detected, but a failure of the second DAG only after the timeout.

HTML reports older than the latest trigger are ignored, so a retry cannot complete with an old report.

## Database

| Table | Content |
|---|---|
| `reports`, `report_files` | Right-of-Way. Only add to these tables, never rename or remove: older DAG versions wrote to them |
| `inspection_reports` | Common fields of Solar and later inspection types |
| `solar_report_details` | Drone model and inspection site |
| `schema_migrations` | Applied migrations |
| `solar_reports`, `solar_report_files` | Unused leftovers of an earlier design |

Right-of-Way is not in `inspection_reports` because its existing reports and an earlier DAG version use `reports`.

`created_at`, `updated_at` and `triggered_at` are UTC. `inspection_datetime` is local time as entered.

**Schema changes:** add a numbered file to `database/migrations/`. The API applies new files on startup. Never edit a file that has been released. `init.sql` is the original schema and stays as it is.

## Adding an inspection type

1. A migration with a `<type>_report_details` table.
2. `database/<type>_queries.py` and `backend/<type>_service.py`.
3. `backend/api/<type>.py`, registered in `backend/api/main.py`.
4. Functions in `frontend/api_client.py` and a page.
