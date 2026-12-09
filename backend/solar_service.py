"""Solar report operations, called by backend/api/solar.py.

A report is created, receives its images in any number of uploads and is then
submitted. Only submit_report() starts the pipeline. backend/status_sync.py
follows the run from there.
"""

import re
from datetime import datetime, timezone
from pathlib import Path

import requests

from backend import airflow, config, status_sync, storage, validation
from backend.errors import (
    DuplicateReportError,
    NotFoundError,
    PipelineError,
    ReportStateError,
    ValidationError,
)
from database import solar_queries as queries

INSPECTION_TYPE = "solar"

JPEG_EXTENSIONS = {".jpg", ".jpeg"}

# DrN-25 thermal IR images come as raw .bin files, each with an .xml file of
# the same name.
RAW_IR_EXTENSIONS = {".bin", ".xml"}
RAW_IR_DRONES = {"DrN-25"}

DATASET_LABELS = {
    "mapping": "Mapping mission: EO images",
    "thermal_eo": "Thermal mission: EO images",
    "thermal_ir": "Thermal mission: IR images",
}


def allowed_extensions(dataset, drone_model):
    """The file extensions a dataset accepts for the drone model."""
    if dataset == "thermal_ir" and drone_model in RAW_IR_DRONES:
        return RAW_IR_EXTENSIONS
    return JPEG_EXTENSIONS


def unpaired_file(filenames):
    """The first .bin without its .xml, or .xml without its .bin, or None."""
    stems = {".bin": set(), ".xml": set()}

    for filename in filenames:
        path = Path(filename)
        if path.suffix.lower() in stems:
            stems[path.suffix.lower()].add(path.stem)

    for suffix, other in ((".bin", ".xml"), (".xml", ".bin")):
        missing = sorted(stems[suffix] - stems[other])
        if missing:
            return f"{missing[0]}{suffix} has no {missing[0]}{other}"

    return None


# ==================================================
# READ
# ==================================================

def list_reports(**filters):
    """filters are the arguments of solar_queries.get_reports()."""
    return queries.get_reports(**filters)


def get_report(report_id):
    report = queries.get_report(report_id)

    if report is None:
        raise NotFoundError("Report not found.")

    return report


def get_files(report_id):
    """Return {dataset: {"file_count", "total_size"}} of the uploaded images."""
    return storage.solar_file_summary(get_report(report_id)["report_name"])


def get_statuses(report_ids):
    """Return {report id: status}."""
    return {row["id"]: row["status"] for row in queries.get_statuses(report_ids)}


def find_html_report(report):
    """Return the Path of the generated HTML report, or None."""
    return storage.find_file(report["output_path"])


# ==================================================
# CREATE AND UPLOAD
# ==================================================

def create_report(
    report_name,
    uav_id,
    inspection_datetime,
    drone_model,
    inspection_site,
):
    """Reserve the report name and its folder. Returns the report ID."""

    # The name becomes a folder name.
    validation.check_report_name(report_name)
    validation.check_drone_model(INSPECTION_TYPE, drone_model)

    report_id = queries.create_report(
        report_name=report_name,
        uav_id=uav_id,
        inspection_datetime=inspection_datetime,
        drone_model=drone_model,
        inspection_site=inspection_site,
        input_path=str(storage.solar_report_dir(report_name)),
    )

    if report_id is None:
        raise DuplicateReportError("A report with this name already exists.")

    try:
        storage.create_solar_dirs(report_name)
    except FileExistsError as error:
        queries.delete_unsubmitted(report_id)
        raise DuplicateReportError(
            "A folder with this report name already exists."
        ) from error
    except OSError:
        queries.delete_unsubmitted(report_id)
        raise

    return report_id


def check_filename(filename, extensions):
    valid = (
        filename
        and len(filename.encode()) <= 200
        and not filename.startswith(".")
        and not re.search(r'[/\\\x00-\x1f]', filename)
        and Path(filename).suffix.lower() in extensions
    )

    if not valid:
        raise ValidationError(
            f"'{filename}' is not an accepted file. Use a plain file name ending "
            f"in {', '.join(sorted(extensions))}."
        )


def add_files(report_id, dataset, files):
    """Save (filename, binary file object) pairs. Returns the dataset's file count.

    A file that was already uploaded is replaced, so clients can retry.
    """

    report = _editable_files(report_id)
    extensions = allowed_extensions(dataset, report["drone_model"])

    for filename, _ in files:
        check_filename(filename, extensions)

    incoming = {filename: storage.file_size(source) for filename, source in files}
    check_folder_size(report, dataset, incoming)

    storage.ensure_room(
        storage.solar_report_dir(report["report_name"]),
        sum(incoming.values()),
    )

    for filename, source in files:
        storage.save_solar_file(report["report_name"], dataset, filename, source)

    return storage.count_solar_files(report["report_name"])[dataset]


def check_folder_size(report, dataset, incoming):
    """Refuse files that would take the dataset over its size limit.

    incoming is {filename: size}. Files with the same names are replaced, so
    their current size does not count.
    """

    sizes = storage.solar_file_sizes(report["report_name"], dataset)
    sizes.update(incoming)
    limit = config.SOLAR_MAX_FOLDER_BYTES

    if sum(sizes.values()) > limit:
        raise ValidationError(
            f"'{DATASET_LABELS[dataset]}' may be at most "
            f"{limit / 1024**3:g} GB in total."
        )


def _editable_files(report_id):
    """The report, if its images may change: before submitting, or after a failure."""

    report = get_report(report_id)

    if report["status"] not in ("Uploading", "Failed"):
        raise ReportStateError(
            "Images can only be changed before submitting the report or after it failed."
        )

    return report


def clear_dataset(report_id, dataset):
    """Delete the images of one dataset, to upload others in their place."""
    report = _editable_files(report_id)
    storage.clear_solar_dataset(report["report_name"], dataset)


def update_report(
    report_id,
    report_name,
    uav_id,
    inspection_datetime,
    drone_model,
    inspection_site,
):
    """Change the inspection information of a Failed report, before retrying it.

    A new report name also renames the report's folder.
    """

    report = get_report(report_id)

    if report["status"] != "Failed":
        raise ReportStateError("Only a failed report can be changed.")

    validation.check_report_name(report_name)
    validation.check_drone_model(INSPECTION_TYPE, drone_model)

    old_name = report["report_name"]
    renamed = report_name != old_name

    if renamed:
        try:
            storage.rename_solar_dir(old_name, report_name)
        except FileExistsError as error:
            raise DuplicateReportError(
                "A folder with this report name already exists."
            ) from error

    try:
        updated = queries.update_details(
            report_id=report_id,
            report_name=report_name,
            uav_id=uav_id,
            inspection_datetime=inspection_datetime,
            drone_model=drone_model,
            inspection_site=inspection_site,
            input_path=str(storage.solar_report_dir(report_name)),
        )
    except Exception:
        if renamed:
            storage.rename_solar_dir(report_name, old_name)
        raise

    if updated is not True and renamed:
        storage.rename_solar_dir(report_name, old_name)

    if updated is None:
        raise DuplicateReportError("A report with this name already exists.")

    if updated is False:
        raise ReportStateError("Only a failed report can be changed.")


def discard_report(report_id):
    """Delete a report that was never submitted, with its images."""

    report = get_report(report_id)

    if not queries.delete_unsubmitted(report_id):
        raise ReportStateError("A submitted report cannot be discarded.")

    storage.delete_solar_dir(report["report_name"])


def delete_report(report_id):
    """Delete a report in any status, with its folder.

    Running pipeline runs are stopped first. If Airflow cannot be reached,
    PipelineError is raised and nothing is deleted.
    """

    report = get_report(report_id)

    if report["status"] in ("Queued", "Processing"):
        _stop_runs(report)

    queries.delete_report(report_id)
    storage.delete_solar_dir(report["report_name"])


def _stop_runs(report):
    """Stop the preprocessing run and, if it has started, the processing run."""

    try:
        if report["pipeline_run_id"]:
            airflow.stop_airflow_run(
                config.SOLAR_PREPROCESSING_DAG_ID,
                report["pipeline_run_id"],
            )

        if report["triggered_at"] is not None:
            second = status_sync.find_processing_run(
                report["report_name"],
                report["triggered_at"].replace(tzinfo=timezone.utc),
            )
            if second is not None and second["state"] in ("queued", "running"):
                airflow.stop_airflow_run(
                    config.SOLAR_PROCESSING_DAG_ID,
                    second["dag_run_id"],
                )
    except requests.RequestException as error:
        raise PipelineError("Could not reach Airflow to stop the run.") from error


def build_zip(report_ids):
    """Zip the HTML reports of several reports.

    Returns (path of a temporary zip file, names of reports without one).
    """
    found = []
    missing = []

    for report_id in report_ids:
        report = get_report(report_id)
        name = f"{report['report_name']}.html"
        path = find_html_report(report)

        if path is None:
            missing.append(name)
        else:
            found.append((path, name))

    return storage.zip_files(found), missing


# ==================================================
# SUBMIT
# ==================================================

def make_metadata(report):
    """Content of report_metadata.json, exactly as the Solar pipeline expects it."""
    return {
        "drone_model": report["drone_model"],
        "UAV_ID": report["uav_id"],
        "report_name": report["report_name"],
        "inspection_site": report["inspection_site"],
        "inspection_datetime": report["inspection_datetime"].strftime("%Y-%m-%d_%H%M%S"),
        "inspection_scope": {
            "mapping": "True",
            "thermal": "True",
        },
    }


def check_files(report, expected_files):
    counts = storage.count_solar_files(report["report_name"])

    for dataset, count in counts.items():
        if count == 0:
            raise ValidationError(f"The dataset '{dataset}' has no images.")

    check_file_types(report)

    if expected_files is None:
        # A retry without changes: the files were checked the first time.
        if report["status"] == "Uploading":
            raise ValidationError("Please state the expected number of files.")
    elif counts != expected_files:
        details = ", ".join(
            f"{dataset}: {count} of {expected_files.get(dataset, 0)}"
            for dataset, count in counts.items()
        )
        raise ValidationError(f"The upload is incomplete ({details}).")


def check_file_types(report):
    """Check the files on disk, as a retry may have changed the drone model."""

    drone_model = report["drone_model"]

    for dataset, label in DATASET_LABELS.items():
        extensions = allowed_extensions(dataset, drone_model)
        names = storage.solar_file_sizes(report["report_name"], dataset)

        if any(Path(name).suffix.lower() not in extensions for name in names):
            raise ValidationError(
                f"'{label}' must be {', '.join(sorted(extensions))} files for "
                f"{drone_model}. Please replace them."
            )

        if extensions == RAW_IR_EXTENSIONS:
            problem = unpaired_file(names)
            if problem:
                raise ValidationError(f"'{label}': {problem}.")


def submit_report(report_id, expected_files=None):
    """Check the upload, write the metadata and start the pipeline.

    expected_files is {dataset: number of files}. It is optional when
    retrying a failed report.
    """

    report = get_report(report_id)

    if report["status"] not in ("Uploading", "Failed"):
        raise ReportStateError("The report has already been submitted.")

    check_files(report, expected_files)
    storage.write_solar_metadata(report["report_name"], make_metadata(report))

    # Whole seconds, because MySQL would round to them, possibly upwards.
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    run_id = f"drovision-solar-{report_id}-{now:%Y%m%dT%H%M%S}"

    if not queries.claim_for_processing(report_id, run_id, now):
        raise ReportStateError("The report has already been submitted.")

    try:
        # If the outcome is unknown, status_sync looks for the run.
        airflow.trigger_run(
            config.SOLAR_PREPROCESSING_DAG_ID,
            run_id,
            {"report_name": report["report_name"]},
        )
    except PipelineError as error:
        queries.update_status(report_id, run_id, "Failed", str(error))
        raise
