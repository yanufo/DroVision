"""Client for the Airflow 2 REST API (/api/v1).

The only module that talks to Airflow. Every failure to get an answer is
raised as PipelineError, so callers never see the HTTP library.
"""

from datetime import datetime, timezone

import requests
from urllib3.exceptions import NewConnectionError

from backend import config
from backend.errors import PipelineError

TIMEOUT_SECONDS = 15


def _request(method, path, **kwargs):
    return requests.request(
        method,
        f"{config.AIRFLOW_URL.rstrip('/')}/api/v1/{path}",
        auth=(config.AIRFLOW_API_USER, config.AIRFLOW_API_PASSWORD),
        timeout=TIMEOUT_SECONDS,
        **kwargs,
    )


def _get_json(path, missing_ok=False, **kwargs):
    """GET a resource. Returns None for 404 if missing_ok. Raises PipelineError."""
    try:
        response = _request("GET", path, **kwargs)
        if missing_ok and response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
    except requests.RequestException as error:
        raise PipelineError("Could not get an answer from Airflow.") from error


def parse_time(text):
    """Airflow times are ISO 8601 with an offset. Returns UTC, or None."""
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def _never_connected(error):
    reason = getattr(error.args[0], "reason", None) if error.args else None
    return (
        isinstance(error, requests.ConnectTimeout)
        or isinstance(reason, NewConnectionError)
    )


def stop_run(dag_id, dag_run_id):
    """Mark a run as failed, which stops its running tasks."""
    try:
        return _request(
            "PATCH",
            f"dags/{dag_id}/dagRuns/{dag_run_id}",
            json={"state": "failed"},
        )
    except requests.RequestException as error:
        raise PipelineError("Could not reach Airflow to stop the run.") from error


def trigger_run(dag_id, run_id, conf):
    """Start a DAG run with an ID chosen by us.

    Returns True if Airflow confirmed the run, False if the outcome is unknown
    (for example the response was lost). Because we know the ID, get_run() can
    tell later. Raises PipelineError if the run certainly did not start.
    """
    try:
        response = _request(
            "POST",
            f"dags/{dag_id}/dagRuns",
            json={"dag_run_id": run_id, "conf": conf},
        )
    except requests.RequestException as error:
        if _never_connected(error):
            raise PipelineError("Could not reach the processing pipeline.") from error
        return False

    # 409: a run with this ID already exists, so an earlier request arrived.
    if response.ok or response.status_code == 409:
        return True

    if response.status_code >= 500:
        return False

    raise PipelineError(
        "The processing pipeline refused the request "
        f"(HTTP {response.status_code})."
    )


def get_run(dag_id, run_id):
    """Return the DAG run as a dict, or None if it does not exist."""
    return _get_json(f"dags/{dag_id}/dagRuns/{run_id}", missing_ok=True)


def get_recent_runs(dag_id):
    """Return the latest 100 runs of a DAG, newest first."""
    return _get_json(
        f"dags/{dag_id}/dagRuns",
        params={"order_by": "-execution_date", "limit": 100},
    )["dag_runs"]


def get_failed_tasks(dag_id, run_id):
    """Return the run's failed task instances, the earliest failure first.

    Tasks that only failed because an earlier one did (upstream_failed) are
    left out: they are not the cause.
    """
    tasks = _get_json(f"dags/{dag_id}/dagRuns/{run_id}/taskInstances")["task_instances"]
    failed = [
        task for task in tasks
        if task.get("state") == "failed"
    ]
    return sorted(failed, key=lambda task: task.get("end_date") or "")
