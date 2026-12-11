"""The form for a new Right-of-Way report.

It decides nothing itself: the server says which files the pickers take
(upload_limits) and what is wrong (POST /row/reports/check), before the
video is sent. See docs/api.md, "Right-of-Way".
"""

from datetime import timedelta

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.confirm import (
    failed_to_start,
    go_to_review,
    md,
    review,
    reviewing,
    when,
)
from frontend.components.drone_select import drone_model_select
from frontend.components.gps import video_created
from frontend.components.prefill import prefill_datetime
from frontend.components.storage_check import (
    check_storage_again,
    format_size,
    storage_notice,
    storage_text,
)
from frontend.components.upload_check import (
    check_failed,
    check_row,
    form_settings,
    picker_types,
    problems_for,
    show_problems,
    types_text,
)
from frontend.paths import IMAGES_DIR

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
    return form_settings()["row_file_types"]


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


def show_file_problems(details, pickers):
    """The server's word on each chosen file (empty, wrong type), under its picker.

    pickers: {"video"|"srt": (upload or None, slot)}. Shown as soon as a file
    is chosen, not only on Next; a picker with no file stays quiet. The check
    is the same, cached, one blocked() makes, so this costs no extra request.
    """
    if all(upload is None for upload, _ in pickers.values()):
        return
    try:
        problems = check_row(
            details,
            file_info(pickers["video"][0]),
            file_info(pickers["srt"][0]),
        )
    except ApiError:
        return  # blocked() reports it on Next
    for kind, (upload, slot) in pickers.items():
        found = problems_for(problems, kind) if upload is not None else []
        if found:
            slot.error("\n\n".join(found))


def row_summary(details, inspection_dt, video, srt, sizes):
    """What is about to be processed, so a mistake stands out."""

    def file_line(upload):
        return f"{md(upload.name)} · {format_size(upload.size)}" if upload else "-"

    lines = [
        f"**Report** {md(details['report_name'])}",
        f"**Drone model** {md(details['drone_model'])}",
        f"**UAV ID** {md(details['uav_id'])}",
        f"**Inspection date/time** {when(inspection_dt)}",
        f"**Safe clearance distance** {details['safe_clearance']} m",
        f"**Video** {file_line(video)}",
        f"**Subtitle (SRT)** {file_line(srt)}",
    ]
    space = storage_text("row", sizes)
    if space:
        lines.append(f"**Disk space** {space}")
    st.markdown("  \n".join(lines))


def blocked(details, video, srt, enough_space, sizes, storage_key):
    """Show why the report cannot start yet, and return True; else False."""

    try:
        problems = check_row(details, file_info(video), file_info(srt))
    except ApiError as error:
        check_failed(error)
        return True

    if problems:
        show_problems(problems)
        return True

    if not enough_space:
        st.error("Not enough free disk space. Tick 'Continue anyway' to proceed.")
        return True

    if not st.session_state.get(storage_key) and not check_storage_again("row", sizes):
        st.error(
            "Free disk space has run low. Click Start Processing again to "
            "review the warning."
        )
        return True

    return False


def details_buttons(review_key, fk):
    """Cancel and Next, under the form."""
    st.divider()
    col1, col2 = st.columns(2)
    if col1.button("Cancel", key=f"cancel_{fk}", use_container_width=True):
        # A new form next time; st.rerun() closes the dialog.
        st.session_state.form_key += 1
        st.rerun()
    col2.button(
        "Next",
        key=f"next_{fk}",
        use_container_width=True,
        type="primary",
        on_click=go_to_review,
        args=(review_key,),
    )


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

    # The form. Hidden, not left out, on the review step: see confirm.py.
    review_key = f"row_review_{fk}"
    form_key = f"row_form_{fk}"

    with st.container(key=form_key):
        st.write("### Inspection Files")

        st.markdown(UPLOADER_CSS, unsafe_allow_html=True)

        types = file_types()

        with st.container(key="row_files"):
            col1, col2 = st.columns(2)

            with col1:
                uploaded_video = file_picker("Choose a MP4 file", types["video"], f"video_{fk}")
                video_slot = st.empty()

            with col2:
                uploaded_srt = file_picker("Choose a SRT file", types["srt"], f"srt_{fk}")
                srt_slot = st.empty()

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

            lowest, highest = form_settings()["safe_clearance_range"]
            safe_clearance = st.number_input(
                "Safe Clearance Distance (m)",
                min_value=lowest,
                max_value=highest,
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

            filled = prefill_datetime(
                f"dt_{fk}",
                uploaded_video and video_created(uploaded_video, f"video_time_{fk}"),
            )
            inspection_dt = st.datetime_input(
                "Inspection Date Time",
                key=f"dt_{fk}",
                step=timedelta(minutes=1),
            )
            if filled:
                st.caption(
                    "Filled in from the video's recording time. Change it if needed."
                )

    # Checked when Next is clicked and on every run of the review, so
    # nothing that changed since (a name taken, the disk filling) slips by.
    details = {
        "report_name": report_name.strip(),
        "drone_model": drone_model,
        "uav_id": selected_id.strip(),
        "inspection_datetime": inspection_dt and inspection_dt.isoformat(),
        "safe_clearance": safe_clearance,
    }
    show_file_problems(
        details,
        {"video": (uploaded_video, video_slot), "srt": (uploaded_srt, srt_slot)},
    )
    ready = reviewing(review_key) and not blocked(
        details, uploaded_video, uploaded_srt, enough_space, sizes, storage_key
    )

    started = review(
        review_key,
        ready,
        form_key,
        lambda: row_summary(details, inspection_dt, uploaded_video, uploaded_srt, sizes),
        "Start Processing",
    )

    if not started:
        if not reviewing(review_key):
            details_buttons(review_key, fk)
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
        failed_to_start(review_key, str(error))
        return

    # --------------------------------------------------
    # Reset form
    # --------------------------------------------------

    st.session_state.form_key += 1

    st.rerun()
