from collections import Counter
from datetime import datetime
from pathlib import PurePosixPath

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.drone_select import drone_model_select
from frontend.components.storage_check import (
    check_storage_again,
    format_size,
    storage_notice,
)

IMAGE_TYPES = ["jpg", "jpeg", "png", "tif", "tiff"]

DATASETS = {
    "mapping": "Mapping mission: EO images",
    "thermal_eo": "Thermal mission: EO images",
    "thermal_ir": "Thermal mission: IR images",
}

# Images per request. Small, so that the progress bar moves.
BATCH_SIZE = 5


# The uploader lists every file of a folder as a chip. Inside the image
# section, show one summary line per folder instead.
HIDE_FILE_CHIPS = """
<style>
.st-key-solar_folders [data-testid="stFileChips"] {
    display: none;
}
</style>
"""


def plain_name(upload):
    """Files from a folder upload may be called "folder/image.jpg"."""
    return PurePosixPath(upload.name.replace("\\", "/")).name


def folder_names(uploads):
    """The top folders the files came from, e.g. {"mapping"}."""
    names = set()
    for upload in uploads:
        parts = PurePosixPath(upload.name.replace("\\", "/")).parts
        names.add(parts[0] if len(parts) > 1 else "")
    return sorted(name for name in names if name)


def folder_uploader(dataset, label, fk):
    """A folder picker that shows a one-line summary instead of every file."""

    clears = st.session_state.setdefault("solar_folder_clears", {})
    clear_id = f"{dataset}_{fk}"
    key = f"solar_{dataset}_{fk}_{clears.get(clear_id, 0)}"

    uploads = st.file_uploader(
        label,
        type=IMAGE_TYPES,
        accept_multiple_files="directory",
        key=key,
    )

    if uploads:
        folders = ", ".join(folder_names(uploads)) or "selected folder"
        size = format_size(sum(upload.size for upload in uploads))
        summary, clear = st.columns([5, 1], vertical_alignment="center")
        summary.text(f"📁 {folders} · {len(uploads)} images · {size}")
        # A new key empties the uploader. A callback, because st.rerun()
        # would close the dialog.
        clear.button(
            "Clear",
            key=f"clear_{key}",
            use_container_width=True,
            on_click=clears.__setitem__,
            args=(clear_id, clears.get(clear_id, 0) + 1),
        )

    return uploads


def find_problem(parameters, datasets):
    """Return a message if the form is incomplete, else None.

    datasets holds the datasets that need new images.
    """

    for dataset, uploads in datasets.items():

        if not uploads:
            return f"Please choose a folder for '{DATASETS[dataset]}'."

        counts = Counter(plain_name(upload) for upload in uploads)
        repeated = [name for name, count in counts.items() if count > 1]

        if repeated:
            return (
                f"'{DATASETS[dataset]}' contains several files called "
                f"{repeated[0]}. File names must be unique."
            )

    if not all(parameters.values()):
        return "Please fill in all inspection information."

    return None


def upload_datasets(report_id, datasets):
    """Upload {dataset: uploads} in batches, with a progress bar. Raises ApiError."""

    total = sum(len(uploads) for uploads in datasets.values())
    sent = 0
    progress = st.progress(0.0, "Uploading. Please keep this window open.")

    for dataset, uploads in datasets.items():
        for start in range(0, len(uploads), BATCH_SIZE):
            batch = uploads[start:start + BATCH_SIZE]
            api_client.upload_solar_files(
                report_id,
                dataset,
                [(plain_name(upload), upload) for upload in batch],
            )
            sent += len(batch)
            progress.progress(sent / total, f"Uploaded {sent} of {total} images")


def send_report(parameters, datasets):
    """Create, upload and submit. Raises ApiError."""

    report_id = api_client.create_solar_report(**parameters)

    try:
        upload_datasets(report_id, datasets)
        api_client.submit_solar_report(
            report_id,
            {dataset: len(uploads) for dataset, uploads in datasets.items()},
        )
    except ApiError as error:
        if error.code == "pipeline_error":
            raise ApiError(
                f"{error} The images are saved. Open the report in the list "
                "to try again.",
                error.code,
            ) from error

        # Free the report name. The server refuses if it was submitted after all.
        try:
            api_client.discard_solar_report(report_id)
        except ApiError:
            pass
        raise


def resend_report(report_id, parameters, datasets, uploaded):
    """Retry a Failed report with changed information and images. Raises ApiError.

    datasets: {dataset: new uploads} replacing the uploaded images of those
    datasets. uploaded: the server's summary from get_solar_files(). On an
    error the report stays Failed, so the user can correct it and try again.
    """

    api_client.update_solar_report(report_id, **parameters)

    for dataset in datasets:
        api_client.clear_solar_dataset(report_id, dataset)

    if datasets:
        upload_datasets(report_id, datasets)

    api_client.submit_solar_report(
        report_id,
        {
            dataset: len(datasets[dataset]) if dataset in datasets
            else uploaded[dataset]["file_count"]
            for dataset in DATASETS
        },
    )


# ==================================================
# RETRY STATE
# ==================================================
# solar_table.py shows the form in place of a Failed report's error when
# st.session_state.solar_retry is that report's ID. Each attempt gets fresh
# widget keys, so a closed form does not come back with old values.

def start_retry(report_id):
    st.session_state.solar_retry = report_id


def close_retry():
    st.session_state.solar_retry = None
    st.session_state.solar_retry_round = st.session_state.get("solar_retry_round", 0) + 1


def uploaded_dataset(dataset, label, summary, replaced, fk):
    """The images already on the server, with a button to replace them."""

    st.markdown(label)
    line, replace = st.columns([5, 1], vertical_alignment="center")
    line.text(
        f"📁 {summary['file_count']} images · "
        f"{format_size(summary['total_size'])} · uploaded"
    )
    replace.button(
        "Replace",
        key=f"replace_{dataset}_{fk}",
        use_container_width=True,
        on_click=replaced.add,
        args=(dataset,),
    )


# ==================================================
# FORM
# ==================================================

def solar_form(report=None):
    """The new-report form, or, given a Failed report, the form to retry it.

    For a retry the fields start with the report's information, and each
    dataset keeps its uploaded images unless the user replaces them.
    """

    retry = report is not None

    if retry:
        round_ = st.session_state.get("solar_retry_round", 0)
        fk = f"r{report['id']}_{round_}"
        try:
            uploaded = api_client.get_solar_files(report["id"])
        except ApiError as error:
            st.error(f"The uploaded images could not be listed: {error}")
            return
        replaced = st.session_state.setdefault(f"solar_replaced_{fk}", set())
    else:
        fk = st.session_state.setdefault("solar_form_key", 0)
        uploaded = None
        replaced = None

    st.write("### Inspection Images")

    st.markdown(HIDE_FILE_CHIPS, unsafe_allow_html=True)

    # The datasets that need new images, {dataset: uploads or None}
    datasets = {}

    with st.container(key="solar_folders"):
        for dataset, label in DATASETS.items():

            if not retry:
                datasets[dataset] = folder_uploader(dataset, label, fk)
                continue

            summary = uploaded[dataset]

            if summary["file_count"] and dataset not in replaced:
                uploaded_dataset(dataset, label, summary, replaced, fk)
                continue

            datasets[dataset] = folder_uploader(dataset, label, fk)

            if summary["file_count"]:
                st.button(
                    f"Keep the {summary['file_count']} uploaded images",
                    key=f"keep_{dataset}_{fk}",
                    on_click=replaced.discard,
                    args=(dataset,),
                )

    sizes = {
        dataset: sum(upload.size for upload in datasets.get(dataset) or [])
        for dataset in DATASETS
    }
    storage_key = f"solar_storage_{fk}"
    enough_space = storage_notice("solar", sizes, key=storage_key)

    st.write("### Inspection Information")

    initial = report or {}

    col1, col2 = st.columns(2)

    with col1:
        report_name = st.text_input(
            "Report Name",
            value=initial.get("report_name", ""),
            key=f"solar_name_{fk}",
            help="Letters, digits, '_' and '-' only",
        )
        drone_model = drone_model_select(
            "solar",
            key=f"solar_drone_{fk}",
            default=initial.get("drone_model"),
        )
        uav_id = st.text_input(
            "UAV ID",
            value=initial.get("uav_id", ""),
            key=f"solar_uav_{fk}",
        )

    with col2:
        inspection_site = st.text_input(
            "Inspection Site",
            value=initial.get("inspection_site", ""),
            key=f"solar_site_{fk}",
        )
        inspection_dt = st.datetime_input(
            "Inspection Date Time",
            value=(
                datetime.fromisoformat(initial["inspection_datetime"])
                if retry else None
            ),
            key=f"solar_dt_{fk}",
        )

    st.divider()

    col1, col2 = st.columns(2)

    if retry:
        col1.button(
            "Cancel",
            key=f"solar_cancel_{fk}",
            use_container_width=True,
            on_click=close_retry,
        )
        start = col2.button(
            "Regenerate Report",
            key=f"solar_start_{fk}",
            use_container_width=True,
            type="primary",
        )
    else:
        if col1.button("Cancel", key=f"solar_cancel_{fk}", use_container_width=True):
            st.session_state.solar_form_key += 1
            st.rerun()

        start = col2.button(
            "Start Processing",
            key=f"solar_start_{fk}",
            use_container_width=True,
            type="primary",
        )

    if not start:
        return

    parameters = {
        "report_name": report_name.strip(),
        "drone_model": drone_model,
        "inspection_site": inspection_site.strip(),
        "uav_id": uav_id.strip(),
        "inspection_datetime": inspection_dt and inspection_dt.isoformat(),
    }

    problem = find_problem(parameters, datasets)

    if problem:
        st.error(problem)
        return

    if not enough_space:
        st.error("Not enough free disk space. Tick 'Continue anyway' to proceed.")
        return

    if (
        any(sizes.values())
        and not st.session_state.get(storage_key)
        and not check_storage_again("solar", sizes)
    ):
        st.error(
            "Free disk space has run low. Click the button again to "
            "review the warning."
        )
        return

    try:
        if retry:
            resend_report(report["id"], parameters, datasets, uploaded)
        else:
            send_report(parameters, datasets)
    except ApiError as error:
        st.error(str(error))
        return

    if retry:
        close_retry()
    else:
        st.session_state.solar_form_key += 1

    st.rerun()


@st.dialog("New Solar Panel Inspection", width="large")
def new_solar_report_dialog():
    solar_form()
