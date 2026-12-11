"""Solar report operations, called by backend/api/solar.py.

A report is created, receives its images in any number of uploads and is then
submitted. Only submit_report() starts the pipeline. backend/solar_status_sync.py
follows the run from there.
"""

from datetime import datetime, timezone

from backend import (
    airflow,
    config,
    image_gps,
    solar_status_sync,
    storage,
    upload_rules,
    validation,
)
from backend.errors import (
    DuplicateReportError,
    NotFoundError,
    PipelineError,
    ReportStateError,
    ValidationError,
)
from database import solar_queries as queries

INSPECTION_TYPE = "solar"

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
# CHECK
# ==================================================

REQUIRED = {
    "inspection_site": "Please enter the inspection site.",
    "uav_id": "Please enter a UAV ID.",
    "inspection_datetime": "Please select an inspection date/time.",
}


def check_report(details, files, report_id=None):
    """Every problem a report would run into, before any file is sent.

    details: the fields of NewSolarReport, any of them empty.
    files: {dataset: {name: size}} of the files the client is about to send.
    report_id: for a Failed report about to be retried. Its datasets that
    are not in files keep their uploaded files, which are checked instead.

    Returns a list of problems (upload_rules.problem), empty if all is well.
    The same rules run again on upload and on submit.
    """

    report = get_report(report_id) if report_id is not None else None

    if report is not None and report["status"] != "Failed":
        raise ReportStateError("Only a failed report can be changed.")

    report_name = details.get("report_name") or ""
    drone_model = details.get("drone_model") or ""

    problems = upload_rules.report_name_problems(report_name)

    if not problems:
        own = report is not None and report["report_name"] == report_name
        if queries.name_taken(report_name, exclude_id=report_id):
            problems.append(upload_rules.problem(
                "report_name", "A report with this name already exists."
            ))
        elif not own and storage.solar_report_dir(report_name).exists():
            problems.append(upload_rules.problem(
                "report_name", "A folder with this report name already exists."
            ))

    drone_problems = validation.drone_model_problems(INSPECTION_TYPE, drone_model)
    problems += drone_problems
    problems += upload_rules.required_problems(details, REQUIRED)

    if report is not None:
        kept = [d for d in upload_rules.SOLAR_DATASETS if d not in files]
        files = {**_files_on_disk(report["report_name"], kept), **files}

    if drone_problems:
        # The file types depend on the drone model; say only what is missing.
        problems += [
            upload_rules.problem(dataset, f"Please choose a folder for '{label}'.")
            for dataset, label in upload_rules.SOLAR_DATASETS.items()
            if not files.get(dataset)
        ]
    else:
        problems += upload_rules.solar_problems(
            drone_model, files, config.SOLAR_MAX_FOLDER_BYTES
        )

    return problems


def location_warnings(locations, report_id=None, sent=()):
    """Warnings if the datasets were taken in different places.

    locations: {dataset: [(lat, lon) or None]}, read by the client from the
    images it is about to send. report_id: a retried report; its datasets
    not in sent (the datasets of the check's files) keep their uploaded
    images, as in check_report(), and their positions are read here.
    Advice only: nothing is ever refused for it.
    """
    locations = dict(locations)

    if report_id is not None:
        report_name = get_report(report_id)["report_name"]
        kept = [d for d in upload_rules.SOLAR_DATASETS if d not in sent]
        for dataset in kept:
            locations[dataset] = [
                image_gps.file_position(path)
                for path in storage.solar_images(report_name, dataset)
            ]

    return upload_rules.location_warnings(locations, config.SOLAR_LOCATION_RADIUS_M)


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


def add_files(report_id, dataset, files):
    """Save (filename, binary file object) pairs. Returns the dataset's file count.

    A file that was already uploaded is replaced, so clients can retry.
    Only the rules about single files apply here, including that each one
    really is a JPEG. The rules about the whole set (duplicates, EO/IR pairs)
    are checked on submit.
    """

    report = _editable_files(report_id)

    incoming = {filename: storage.file_size(source) for filename, source in files}
    heads = {filename: storage.file_head(source, upload_rules.HEAD_BYTES)
             for filename, source in files}

    # Files with the same names are replaced, so their current size does not count.
    sizes = storage.solar_file_sizes(report["report_name"], dataset)
    sizes.update(incoming)

    # Content only once the names are right: a.txt is wrong for its name.
    # An empty file is named as empty, not as "not a JPEG".
    upload_rules.raise_first(
        upload_rules.solar_file_problems(dataset, report["drone_model"], incoming)
        or upload_rules.empty_problems(
            dataset, upload_rules.SOLAR_DATASETS[dataset], incoming
        )
        or upload_rules.content_problems(dataset, heads)
    )
    upload_rules.raise_first(upload_rules.size_problems(
        dataset, sum(sizes.values()), config.SOLAR_MAX_FOLDER_BYTES
    ))

    storage.ensure_room(
        storage.solar_report_dir(report["report_name"]),
        sum(incoming.values()),
    )

    for filename, source in files:
        storage.save_solar_file(report["report_name"], dataset, filename, source)

    return storage.count_solar_files(report["report_name"])[dataset]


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
    """Stop the preprocessing run and, if it has started, the processing run.

    Raises PipelineError if Airflow cannot be reached.
    """

    if report["pipeline_run_id"]:
        airflow.stop_run(
            config.SOLAR_PREPROCESSING_DAG_ID,
            report["pipeline_run_id"],
        )

    if report["triggered_at"] is not None:
        second = solar_status_sync.find_processing_run(
            report["report_name"],
            report["triggered_at"].replace(tzinfo=timezone.utc),
        )
        if second is not None and second["state"] in ("queued", "running"):
            airflow.stop_run(
                config.SOLAR_PROCESSING_DAG_ID,
                second["dag_run_id"],
            )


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


def _files_on_disk(report_name, datasets=upload_rules.SOLAR_DATASETS):
    """{dataset: {name: size}} of the uploaded files."""
    return {
        dataset: storage.solar_file_sizes(report_name, dataset)
        for dataset in datasets
    }


def check_files(report, expected_files):
    """Check the files on disk before processing.

    All rules again, as a retry may have changed the drone model, and the
    handover to the pipeline must hold.
    """

    files = _files_on_disk(report["report_name"])

    upload_rules.raise_first(upload_rules.solar_problems(
        report["drone_model"], files, config.SOLAR_MAX_FOLDER_BYTES
    ))

    counts = {dataset: len(names) for dataset, names in files.items()}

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
        # If the outcome is unknown, solar_status_sync looks for the run.
        airflow.trigger_run(
            config.SOLAR_PREPROCESSING_DAG_ID,
            run_id,
            {"report_name": report["report_name"]},
        )
    except PipelineError as error:
        queries.update_status(report_id, run_id, "Failed", str(error))
        raise
