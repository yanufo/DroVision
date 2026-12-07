import streamlit as st

from backend import report_service
from backend.errors import ReportError
from frontend.paths import IMAGES_DIR


# ==================================================
# UPLOAD DIALOG
# ==================================================

@st.dialog("New Inspection Report", width="large")
def new_report_dialog():

    if "inspection_type" not in st.session_state:
        st.session_state.inspection_type = None

    # Selection screen
    if st.session_state.inspection_type is None:

        st.button(
            "Row Inspection",
            use_container_width=True,
            on_click=lambda: setattr(
                st.session_state,
                "inspection_type",
                "row",
            ),
        )

        return

    # ==================================================
    # ROW INSPECTION
    # ==================================================

    if st.session_state.inspection_type == "row":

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

        col1, col2 = st.columns(2)

        with col1:
            uploaded_video = st.file_uploader(
                "Choose a MP4 file",
                type=["mp4"],
                key=f"video_{fk}",
            )

        with col2:
            uploaded_srt = st.file_uploader(
                "Choose a SRT file",
                type=["srt"],
                key=f"srt_{fk}",
            )

        # --------------------------------------------------
        # Inspection information
        # --------------------------------------------------

        st.write("### Inspection Information")

        col1, col2 = st.columns(2)

        with col1:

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
            st.session_state.inspection_type = None

            st.rerun()

        # --------------------------------------------------
        # Start Processing
        # --------------------------------------------------

        if start:

            try:
                report_service.create_report(
                    uav_id=selected_id,
                    inspection_dt=inspection_dt,
                    safe_clearance=safe_clearance,
                    video=uploaded_video,
                    srt=uploaded_srt,
                )
            except ReportError as error:
                st.error(str(error))
                return

            # --------------------------------------------------
            # Reset form
            # --------------------------------------------------

            st.session_state.form_key += 1
            st.session_state.inspection_type = None

            st.rerun()


# ==================================================
# MAIN BUTTON
# ==================================================

def show_new_report():

    if "form_key" not in st.session_state:
        st.session_state.form_key = 0

    if st.button(
        "➕ New Report",
        type="primary",
        use_container_width=True,
    ):

        new_report_dialog()
