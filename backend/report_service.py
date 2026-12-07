"""Report operations.

This is the backend's public interface: the Streamlit frontend calls these
functions, and future API endpoints should call the same ones.
"""

from datetime import datetime

from backend import airflow, config, storage
from backend.errors import DuplicateReportError, ValidationError
from database import queries


# ==================================================
# READ
# ==================================================

def list_reports():
    return queries.get_all_reports()


def get_report(report_id):
    """Return the report with its output file paths, or None."""
    return queries.get_report_by_id(report_id)


def get_statuses(report_ids):
    """Return {report id: status}."""
    return {
        report["id"]: report["status"]
        for report in queries.get_reports_status_by_ids(report_ids)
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


def create_report(uav_id, inspection_dt, safe_clearance, video, srt):
    """Register a report and hand its files to Airflow. Returns the report ID.

    video and srt are binary file objects.
    Raises ValidationError or DuplicateReportError.
    """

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

    status = "Queued" if queries.has_processing_report() else "Processing"

    filename = make_filename(uav_id, inspection_dt, safe_clearance)

    if queries.has_duplicate_report(filename):
        raise DuplicateReportError("Report already exists.")

    report_id = queries.create_report(
        filename=filename,
        uav_id=uav_id,
        inspection_datetime=inspection_dt,
        safe_clearance=safe_clearance,
        status=status,
    )

    storage.save_input_files(filename, video, srt)

    return report_id


# ==================================================
# DELETE
# ==================================================

def delete_report(report_id):
    """Stop any Airflow run, then delete the report's records and files."""

    dag_run_id = queries.get_all_dag_run_id(report_id)
    filename = queries.get_all_filename(report_id)

    if dag_run_id:
        airflow.stop_airflow_run(
            dag_id=config.AIRFLOW_DAG_ID,
            dag_run_id=dag_run_id,
        )

    queries.delete_from_database(report_id)

    storage.delete_input_files(filename)
    storage.delete_output_files(filename)


# ==================================================
# FILES
# ==================================================

def get_report_file(report, kind):
    """Return the bytes of a file recorded for a report, or None if missing.

    report comes from get_report(); kind is "report", "video" or "debug".
    """
    return storage.read_file(report[f"{kind}_path"])


def get_output_file(filename, extension):
    """Return the bytes of one output file ("mp4" or "html"), or None."""
    return storage.read_output_file(f"{filename}.{extension}")


def build_zip(filenames, extensions):
    """Zip the output files of several reports.

    Returns (zip buffer, names of files that could not be found).
    """
    return storage.zip_output_files(
        f"{filename}.{extension}"
        for filename in filenames
        for extension in extensions
    )
