"""Keeps the status of Right-of-Way reports in step with Airflow.

The EGATWorkflowPipeline DAG is started by the .dropbox file, not by this
application, and does not write to MySQL. Its runs carry the report filename
(the pipeline filename, not the report name) in conf.InspectionSubfolder, so
they can be found through the Airflow API.
The DAG needs no changes for this.
"""

import logging
import os
from datetime import datetime, timedelta, timezone

from backend import airflow, config, failure_messages, storage
from database import row_queries as queries

logger = logging.getLogger(__name__)

# Clock difference allowed between this server and Airflow.
CLOCK_SKEW = timedelta(minutes=1)

STATES = {
    "queued": "Queued",
    "running": "Processing",
    "success": "Completed",
    "failed": "Failed",
}


def parse_time(text):
    """Airflow times are ISO 8601 with an offset. Returns UTC, or None."""
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def as_utc(value):
    """created_at comes from MySQL as naive UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def run_filename(run):
    """The report filename a run belongs to, or None."""
    subfolder = (run.get("conf") or {}).get("InspectionSubfolder")
    if not subfolder:
        return None
    name = os.path.basename(str(subfolder).rstrip("/"))
    return os.path.splitext(name)[0]


def run_time(run):
    return parse_time(
        run.get("logical_date") or run.get("execution_date") or run.get("start_date")
    )


def find_run(filename, created_at):
    """Return the newest run for this report, or None.

    Runs from before the upload belong to an earlier report with the same name.
    """
    created_at = as_utc(created_at)

    for run in airflow.get_recent_runs(config.AIRFLOW_DAG_ID):
        if run_filename(run) != filename:
            continue

        started = run_time(run)
        if created_at is None or started is None or started >= created_at - CLOCK_SKEW:
            return run

    return None


def evaluate(report, now):
    """Return (status, pipeline_run_id, error message)."""

    run_id = report["pipeline_run_id"]

    if run_id:
        run = airflow.get_run(config.AIRFLOW_DAG_ID, run_id)
        if run is None:
            return (
                "Failed",
                run_id,
                "The pipeline run was removed before it finished. "
                "Upload the report again.",
            )
    else:
        run = find_run(report["filename"], report["created_at"])

    if run is None:
        created_at = as_utc(report["created_at"])
        timeout = timedelta(minutes=config.ROW_START_TIMEOUT_MINUTES)
        if created_at is None or now - created_at > timeout:
            return (
                "Failed",
                None,
                f"Processing did not start within {config.ROW_START_TIMEOUT_MINUTES:g} minutes. "
                "The pipeline may be stopped. Contact the administrator, "
                "then upload the report again.",
            )
        return "Queued", None, None

    status = STATES.get(run["state"], "Processing")
    error = None
    if status == "Failed":
        error = failure_messages.explain(config.AIRFLOW_DAG_ID, run["dag_run_id"])
    return status, run["dag_run_id"], error


def save_output_paths(report):
    """The same paths the modified DAG used to record."""
    filename = report["filename"]
    debug = storage.find_row_debug_video(filename)

    queries.save_report_files(
        report["id"],
        str(config.OUTPUT_DIR / f"{filename}.html"),
        str(config.OUTPUT_DIR / f"{filename}.mp4"),
        str(debug) if debug else None,
    )


def sync_once():
    for report in queries.get_unfinished_reports():
        try:
            status, run_id, error = evaluate(report, datetime.now(timezone.utc))

            if status == report["status"] and run_id == report["pipeline_run_id"]:
                continue

            # Paths first, so a Completed report always has them.
            if status == "Completed":
                save_output_paths(report)

            queries.update_status(report["id"], status, run_id, error)
        except Exception as error:
            # Usually Airflow is unreachable. The status stays as it is and
            # the next round tries again.
            logger.warning("Could not check report %s: %s", report["id"], error)
