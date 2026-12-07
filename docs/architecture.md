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

`tests/test_layers.py` fails if the frontend imports the backend, or the backend imports Streamlit.

## Right-of-Way workflow

1. The API inserts a row in `reports`: `Processing`, or `Queued` if another report is being processed.
2. It saves `<uav>_<YYYY-MM-DD>_<HHMMSS>_<clearance>.mp4` and `.srt` in `directories.input`.
3. It creates an empty `.dropbox` file with the same name. **This starts the DAG**, so it always comes last.
4. The DAG is expected to write `status`, `dag_run_id` and `report_files` to MySQL itself. The application never sets them.

If saving fails, the row and the files are removed.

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
| `reports`, `report_files` | Right-of-Way. Also used by its DAG: only add to these tables, never rename or remove |
| `inspection_reports` | Common fields of Solar and later inspection types |
| `solar_report_details` | Drone model and inspection site |
| `schema_migrations` | Applied migrations |
| `solar_reports`, `solar_report_files` | Unused leftovers of an earlier design |

Right-of-Way is not in `inspection_reports` because its DAG uses `reports` with SQL outside this repository. Solar rows in that table could disturb its queue.

`created_at`, `updated_at` and `triggered_at` are UTC. `inspection_datetime` is local time as entered.

**Schema changes:** add a numbered file to `database/migrations/`. The API applies new files on startup. Never edit a file that has been released. `init.sql` is the original schema and stays as it is.

## Adding an inspection type

1. A migration with a `<type>_report_details` table.
2. `database/<type>_queries.py` and `backend/<type>_service.py`.
3. `backend/api/<type>.py`, registered in `backend/api/main.py`.
4. Functions in `frontend/api_client.py` and a page.
