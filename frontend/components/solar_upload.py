from collections import Counter
from pathlib import PurePosixPath

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError

IMAGE_TYPES = ["jpg", "jpeg", "png", "tif", "tiff"]

DATASETS = {
    "mapping": "Mapping mission: EO images",
    "thermal_eo": "Thermal mission: EO images",
    "thermal_ir": "Thermal mission: IR images",
}

# Images per request. Small, so that the progress bar moves.
BATCH_SIZE = 5


def plain_name(upload):
    """Files from a folder upload may be called "folder/image.jpg"."""
    return PurePosixPath(upload.name.replace("\\", "/")).name


def find_problem(parameters, datasets):
    """Return a message if the form is incomplete, else None."""

    if not all(parameters.values()):
        return "Please fill in all inspection information."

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

    return None


def send_report(parameters, datasets):
    """Create, upload and submit. Raises ApiError."""

    total = sum(len(uploads) for uploads in datasets.values())
    sent = 0
    progress = st.progress(0.0, "Uploading. Please keep this window open.")

    report_id = api_client.create_solar_report(**parameters)

    try:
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


@st.dialog("New Solar Panel Inspection", width="large")
def new_solar_report_dialog():

    fk = st.session_state.setdefault("solar_form_key", 0)

    st.write("### Inspection Information")

    col1, col2 = st.columns(2)

    with col1:
        report_name = st.text_input(
            "Report Name",
            key=f"solar_name_{fk}",
            help="Letters, digits, '_' and '-' only",
        )
        drone_model = st.text_input("Drone Model", key=f"solar_drone_{fk}")
        uav_id = st.text_input("UAV ID", key=f"solar_uav_{fk}")

    with col2:
        inspection_site = st.text_input("Inspection Site", key=f"solar_site_{fk}")
        inspection_dt = st.datetime_input(
            "Inspection Date Time",
            value=None,
            key=f"solar_dt_{fk}",
        )

    st.write("### Inspection Images")

    datasets = {
        dataset: st.file_uploader(
            label,
            type=IMAGE_TYPES,
            accept_multiple_files="directory",
            key=f"solar_{dataset}_{fk}",
        )
        for dataset, label in DATASETS.items()
    }

    st.divider()

    col1, col2 = st.columns(2)

    if col1.button("Cancel", key=f"solar_cancel_{fk}", use_container_width=True):
        st.session_state.solar_form_key += 1
        st.rerun()

    if col2.button(
        "Start Processing",
        key=f"solar_start_{fk}",
        use_container_width=True,
        type="primary",
    ):
        parameters = {
            "report_name": report_name.strip(),
            "drone_model": drone_model.strip(),
            "inspection_site": inspection_site.strip(),
            "uav_id": uav_id.strip(),
            "inspection_datetime": inspection_dt and inspection_dt.isoformat(),
        }

        problem = find_problem(parameters, datasets)

        if problem:
            st.error(problem)
            return

        try:
            send_report(parameters, datasets)
        except ApiError as error:
            st.error(str(error))
            return

        st.session_state.solar_form_key += 1
        st.rerun()
