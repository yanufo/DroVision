"""The form for a new Right-of-Way report.

It decides nothing itself: the server says which files the pickers take
(upload_limits) and what is wrong (POST /row/reports/check), before the
video is sent. See docs/api.md, "Right-of-Way".
"""

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.drone_select import drone_model_select
from frontend.components.storage_check import check_storage_again, storage_notice
from frontend.components.upload_check import (
    check_failed,
    check_row,
    picker_types,
    show_problems,
    types_text,
    upload_limits,
)
from frontend.paths import IMAGES_DIR

# If the server cannot say; the check will then report the problem.
DEFAULT_FILE_TYPES = {"video": [".mp4"], "srt": [".srt"]}

# Streamlit has no option for the texts of a file picker, so CSS replaces
# "Upload" on the button and hides Streamlit's limit line: the caption under
# each picker says it all.
# The selectors follow Streamlit 1.61's DOM; if an upgrade changes it,
# Streamlit's own wording comes back and nothing breaks.
UPLOADER_CSS = """
<style>
.st-key-row_files [data-testid="stFileUploaderDropzoneInstructions"],
.st-key-row_files [data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"] p {
    display: none;
}
.st-key-row_files [data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"]::after {
    content: "Upload file";
}
</style>
"""


def max_file_size_text():
    """Streamlit's per-file upload limit, e.g. "2 GB" for 2000 MB."""
    megabytes = st.get_option("server.maxUploadSize")
    if megabytes < 1000:
        return f"{megabytes} MB"
    return f"{round(megabytes / 1024, 1):g} GB"


def file_types():
    try:
        return upload_limits()["row_file_types"]
    except ApiError:
        return DEFAULT_FILE_TYPES


def file_picker(label, types, key):
    """A single-file picker with a hint that files can be dragged onto it."""
    upload = st.file_uploader(label, type=picker_types(types), key=key)
    st.caption(
        "Drag and drop a file, or click Upload file. "
        f"Max {max_file_size_text()} · {types_text(types)}"
    )
    return upload


def file_info(upload):
    """(name, size) for the check, or None."""
    return (upload.name, upload.size) if upload is not None else None


# ==================================================
# UPLOAD DIALOG
# ==================================================

@st.dialog("New Right-of-Way Inspection", width="large")
def new_row_report_dialog():

    # --------------------------------------------------
    # Form key
    # --------------------------------------------------

    if "form_key" not in st.session_state:
        st.session_state.form_key = 0

    fk = st.session_state.form_key

    # --------------------------------------------------
    # Upload files
    # --------------------------------------------------

    st.write("### Inspection Files")

    st.markdown(UPLOADER_CSS, unsafe_allow_html=True)

    types = file_types()

    with st.container(key="row_files"):
        col1, col2 = st.columns(2)

        with col1:
            uploaded_video = file_picker("Choose a MP4 file", types["video"], f"video_{fk}")

        with col2:
            uploaded_srt = file_picker("Choose a SRT file", types["srt"], f"srt_{fk}")

    sizes = {
        "video": uploaded_video.size if uploaded_video else 0,
        "srt": uploaded_srt.size if uploaded_srt else 0,
    }
    storage_key = f"row_storage_{fk}"
    enough_space = storage_notice("row", sizes, key=storage_key)

    # --------------------------------------------------
    # Inspection information
    # --------------------------------------------------

    st.write("### Inspection Information")

    col1, col2 = st.columns(2)

    with col1:

        report_name = st.text_input(
            "Report Name",
            key=f"name_{fk}",
            help="Letters, digits, '_' and '-' only. Shown in the report list; "
            "processing still names the files after UAV ID, date/time and "
            "safe clearance distance.",
        )

        drone_model = drone_model_select("row", key=f"drone_{fk}")

        selected_id = st.text_input(
            "UAV ID",
            key=f"uav_{fk}",
        )

        safe_clearance = st.number_input(
            "Safe Clearance Distance (m)",
            min_value=0,
            max_value=200,
            value=None,
            placeholder="0",
            key=f"sc_{fk}",
        )

        with st.expander("ℹ️ What is Safe Clearance Distance?"):
            st.write('''
                Safe clearance distance is the mandatory minimum distance from electrical line and people, buildings, trees, or equipment to stop electric shocks and arcing
            ''')
            st.image(IMAGES_DIR / "safe_clear_distance_info.png")

    with col2:

        inspection_dt = st.datetime_input(
            "Inspection Date Time",
            value=None,
            key=f"dt_{fk}",
        )

    st.divider()

    # --------------------------------------------------
    # Buttons
    # --------------------------------------------------

    col1, col2 = st.columns(2)

    with col1:
        cancel = st.button(
            "Cancel",
            key=f"cancel_{fk}",
            use_container_width=True,
        )

    with col2:
        start = st.button(
            "Start Processing",
            key=f"start_{fk}",
            use_container_width=True,
            type="primary",
        )

    # --------------------------------------------------
    # Cancel
    # --------------------------------------------------

    if cancel:

        st.session_state.form_key += 1
    
        st.rerun()

    # --------------------------------------------------
    # Start Processing
    # --------------------------------------------------

    if start:

        details = {
            "report_name": report_name.strip(),
            "drone_model": drone_model,
            "uav_id": selected_id.strip(),
            "inspection_datetime": inspection_dt and inspection_dt.isoformat(),
            "safe_clearance": safe_clearance,
        }

        try:
            problems = check_row(
                details, file_info(uploaded_video), file_info(uploaded_srt)
            )
        except ApiError as error:
            check_failed(error)
            return

        if problems:
            show_problems(problems)
            return

        if not enough_space:
            st.error("Not enough free disk space. Tick 'Continue anyway' to proceed.")
            return

        if not st.session_state.get(storage_key) and not check_storage_again("row", sizes):
            st.error(
                "Free disk space has run low. Click Start Processing again to "
                "review the warning."
            )
            return

        try:
            with st.spinner("Uploading. Please keep this window open."):
                api_client.create_row_report(
                    report_name=report_name.strip(),
                    drone_model=drone_model,
                    uav_id=selected_id.strip(),
                    inspection_datetime=inspection_dt,
                    safe_clearance=safe_clearance,
                    video=uploaded_video,
                    srt=uploaded_srt,
                )
        except ApiError as error:
            st.error(str(error))
            return

        # --------------------------------------------------
        # Reset form
        # --------------------------------------------------

        st.session_state.form_key += 1
    
        st.rerun()
