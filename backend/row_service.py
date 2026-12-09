"""Right-of-Way report operations, called by backend/api/row.py.

The Airflow DAG starts when the .dropbox file appears. backend/row_status_sync.py
then follows the run and records status, pipeline_run_id and the output paths.

The pipeline still works with the generated filename (make_filename). The
report name entered by the user is only displayed for now.
"""

from datetime import datetime

import requests

from backend import airflow, config, row_status_sync, storage, validation
from backend.errors import (
    DuplicateReportError,
    NotFoundError,
    PipelineError,
    ValidationError,
)
from database import row_queries as queries

INSPECTION_TYPE = "row"


# ==================================================
# READ
# ==================================================

OUTPUT_EXTENSIONS = {"report": "html", "video": "mp4"}


def list_reports(**filters):
    """filters are the arguments of row_queries.get_reports()."""
    return queries.get_reports(**filters)


def get_report(report_id):
    """Return the report with its output file paths. Raises NotFoundError."""
    report = queries.get_report_by_id(report_id)

    if report is None:
        raise NotFoundError("Report not found.")

    return report


def get_statuses(report_ids):
    """Return {report id: status}."""
    return {
        report["id"]: report["status"]
        for report in queries.get_statuses(report_ids)
    }


# ==================================================
# CREATE
# ==================================================

def make_filename(
    uav_id: str,
    inspection_dt: datetime,
    safe_clearance,
) -> str:

    date_str = inspection_dt.strftime("%Y-%m-%d")
    time_str = inspection_dt.strftime("%H%M%S")

    return f"{uav_id}_{date_str}_{time_str}_{safe_clearance}"


def create_report(
    report_name,
    drone_model,
    uav_id,
    inspection_dt,
    safe_clearance,
    video,
    srt,
):
    """Register a report and hand its files to Airflow. Returns the report ID.

    video and srt are binary file objects.
    Raises ValidationError or DuplicateReportError.
    """

    validation.check_report_name(report_name)

    if video is None:
        raise ValidationError("Please upload an MP4 file.")

    if srt is None:
        raise ValidationError("Please upload an SRT file.")

    if not uav_id or not uav_id.strip():
        raise ValidationError("Please enter a UAV ID.")

    if safe_clearance is None:
        raise ValidationError("Please enter the Safe Clearance Distance.")

    if inspection_dt is None:
        raise ValidationError("Please select an inspection date/time.")

    validation.check_drone_model(INSPECTION_TYPE, drone_model)

    storage.ensure_room(
        config.INPUT_DIR,
        storage.file_size(video) + storage.file_size(srt),
    )

    filename = make_filename(uav_id, inspection_dt, safe_clearance)

    report_id, taken = queries.create_report(
        report_name=report_name,
        drone_model=drone_model,
        uav_id=uav_id,
        inspection_datetime=inspection_dt,
        safe_clearance=safe_clearance,
        filename=filename,
        input_path=str(config.INPUT_DIR / filename),
    )

    if taken == "report_name":
        raise DuplicateReportError("A report with this name already exists.")

    if taken == "filename":
        raise DuplicateReportError(
            "A report for this UAV ID, inspection date/time and safe clearance "
            "distance already exists."
        )

    try:
        storage.save_input_files(filename, video, srt)
    except Exception:
        # Otherwise the report would wait for a run that never comes.
        queries.delete_report(report_id)
        storage.delete_input_files(filename)
        raise

    return report_id


# ==================================================
# DELETE
# ==================================================

def delete_report(report_id):
    """Stop any Airflow run, then delete the report's records and files."""

    report = get_report(report_id)
    filename = report["filename"]
    run_id = report["pipeline_run_id"] or _find_unrecorded_run(report)

    if run_id:
        airflow.stop_airflow_run(
            dag_id=config.AIRFLOW_DAG_ID,
            dag_run_id=run_id,
        )

    queries.delete_report(report_id)

    storage.delete_input_files(filename)
    storage.delete_output_files(filename)


def _find_unrecorded_run(report):
    """The run of an unfinished report whose run ID is not stored yet, or None."""

    if report["status"] not in ("Queued", "Processing"):
        return None

    try:
        run = row_status_sync.find_run(report["filename"], report["created_at"])
    except requests.RequestException as error:
        raise PipelineError("Could not reach Airflow to stop the run.") from error

    return run["dag_run_id"] if run else None


# ==================================================
# FILES
# ==================================================

def find_report_file(report, kind):
    """Return the Path of an output file, or None if missing.

    report comes from get_report(); kind is "report", "video" or "debug".
    """
    path = storage.find_file(report[f"{kind}_path"])

    if path is None and kind in OUTPUT_EXTENSIONS:
        path = storage.find_file(
            config.OUTPUT_DIR / f"{report['filename']}.{OUTPUT_EXTENSIONS[kind]}"
        )

    if path is None and kind == "debug":
        path = storage.find_row_debug_video(report["filename"])

    return path


def build_zip(report_ids, kinds):
    """Zip the output files of several reports.

    Returns (path of a temporary zip file, names of files that were not found).
    """
    found = []
    missing = []

    for report_id in report_ids:
        report = get_report(report_id)

        for kind in kinds:
            name = f"{report['filename']}.{OUTPUT_EXTENSIONS[kind]}"
            path = find_report_file(report, kind)

            if path is None:
                missing.append(name)
            else:
                found.append((path, name))

    return storage.zip_files(found), missing
