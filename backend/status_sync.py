"""Keeps the status of Solar reports in step with Airflow.

The same thread also runs backend/row_status_sync.py for Right-of-Way.

The Solar pipeline has two DAGs. The application triggers the first one, which
starts the second one. A report is therefore only complete when the HTML report
exists, not when the first run succeeds. The DAGs need no changes for this.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from backend import airflow, config, failure_messages, row_status_sync, storage
from database import solar_queries as queries

logger = logging.getLogger(__name__)

# How long Airflow may take to show a run that was just triggered.
TRIGGER_GRACE = timedelta(minutes=1)

# How long the HTML report may take to appear after the last run succeeded.
OUTPUT_GRACE = timedelta(minutes=5)

# Without a second run to ask, the HTML report counts as finished when it has
# not changed for this long.
HTML_STABLE_SECONDS = 60


def parse_time(text):
    return datetime.fromisoformat(text) if text else None


def find_processing_run(report_name, triggered_at):
    """Return the second DAG's run for this report, or None."""

    if not config.SOLAR_PROCESSING_DAG_ID:
        return None

    for run in airflow.get_recent_runs(config.SOLAR_PROCESSING_DAG_ID):
        started = parse_time(run.get("start_date"))
        is_current = started is None or started >= triggered_at

        if is_current and (run.get("conf") or {}).get("report_name") == report_name:
            return run

    return None


def evaluate(report, now):
    """Return (status, error message, path of the HTML report)."""

    triggered_at = report["triggered_at"].replace(tzinfo=timezone.utc)
    first = airflow.get_run(
        config.SOLAR_PREPROCESSING_DAG_ID,
        report["pipeline_run_id"],
    )

    if first is None:
        if now - triggered_at < TRIGGER_GRACE:
            return "Queued", None, None
        return (
            "Failed",
            "The processing pipeline did not accept the report. "
            "Try again. If it fails again, contact the administrator.",
            None,
        )

    if first["state"] == "queued":
        return "Queued", None, None

    if first["state"] == "failed":
        message = failure_messages.explain(
            config.SOLAR_PREPROCESSING_DAG_ID, report["pipeline_run_id"]
        )
        return "Failed", message, None

    if first["state"] != "success":
        return "Processing", None, None

    second = find_processing_run(report["report_name"], triggered_at)

    if second is not None and second["state"] == "failed":
        message = failure_messages.explain(
            config.SOLAR_PROCESSING_DAG_ID, second.get("dag_run_id")
        )
        return "Failed", message, None

    if second is not None and second["state"] != "success":
        return "Processing", None, None

    # An HTML report from before the trigger belongs to an earlier attempt.
    html = storage.find_solar_html(report["report_name"], triggered_at.timestamp())

    if second is not None:
        if html is not None:
            return "Completed", None, str(html)
        ended = parse_time(second.get("end_date")) or now
        if now - ended > OUTPUT_GRACE:
            return (
                "Failed",
                "Processing finished, but no report was produced. "
                "Try again. If it fails again, contact the administrator.",
                None,
            )
        return "Processing", None, None

    if html is not None:
        if now.timestamp() - html.stat().st_mtime >= HTML_STABLE_SECONDS:
            return "Completed", None, str(html)
        return "Processing", None, None

    ended = parse_time(first.get("end_date")) or now
    if now - ended > timedelta(hours=config.SOLAR_TIMEOUT_HOURS):
        return (
            "Failed",
            f"No report was produced within {config.SOLAR_TIMEOUT_HOURS:g} hours. "
            "The pipeline may have stopped. Contact the administrator, then try again.",
            None,
        )

    return "Processing", None, None


def sync_once():
    for report in queries.get_reports(statuses=["Queued", "Processing"]):
        try:
            status, error, html = evaluate(report, datetime.now(timezone.utc))

            if status != report["status"]:
                queries.update_status(
                    report["id"],
                    report["pipeline_run_id"],
                    status,
                    error,
                    html,
                )
        except Exception as error:
            # Usually Airflow is unreachable. The status stays as it is and
            # the next round tries again.
            logger.warning("Could not check solar report %s: %s", report["id"], error)


def _run_forever():
    while True:
        try:
            sync_once()
        except Exception as error:
            logger.warning("Solar status check failed: %s", error)

        try:
            row_status_sync.sync_once()
        except Exception as error:
            logger.warning("Right-of-Way status check failed: %s", error)

        time.sleep(config.STATUS_SYNC_SECONDS)


def start():
    threading.Thread(target=_run_forever, name="status-sync", daemon=True).start()
