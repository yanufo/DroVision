from datetime import datetime

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.download import solar_download_dialog
from frontend.components.preview import inject_preview_drawer_css, themed_html
from frontend.components.report_actions import action_bar, checkbox_key
from frontend.components.solar_upload import solar_form, start_retry
from frontend.components.status import refresh_statuses

# Retry of Failed reports from the report dialog. Hidden for now, kept for
# later use: set to True to offer "Try again" again.
SOLAR_RETRY_ENABLED = False

COL_WEIGHTS = [1, 4, 4, 2, 2, 3, 2]
HEADERS = [
    "Select",
    "Report Name",
    "Inspection Site",
    "Drone Model",
    "UAV ID",
    "Inspection Date Time",
    "Status",
]


def show_html_report(report):

    html = api_client.get_solar_html(report["id"])

    if html is None:
        st.warning("The HTML report could not be found.")
        return

    st.iframe(
        themed_html(html),
        height=650,
    )
    st.download_button(
        "⬇ Download report",
        data=html,
        file_name=f"{report['report_name']}.html",
        mime="text/html",
    )


@st.dialog("Solar Panel Inspection", width="large")
def solar_report_dialog(report_id):
    """Preview a completed report, or offer what can be done with others."""

    try:
        report = api_client.get_solar_report(report_id)
        st.caption(
            f"{report['report_name']} · {report['inspection_site']} · "
            f"{report['drone_model']} · UAV {report['uav_id']} · "
            f"{report['inspection_datetime'].replace('T', ' ')}"
        )

        if report["status"] == "Completed":
            inject_preview_drawer_css()
            show_html_report(report)

        elif report["status"] == "Failed":
            st.error(report["error_message"] or "Processing failed.")

            if not SOLAR_RETRY_ENABLED:
                pass
            elif st.session_state.get("solar_retry") == report_id:
                # Correct the information or images, then regenerate.
                solar_form(report)
            else:
                # A callback, because st.rerun() would close the dialog.
                st.button(
                    "Try again",
                    type="primary",
                    on_click=start_retry,
                    args=(report_id,),
                )

        elif report["status"] == "Uploading":
            st.info(
                "The images are still being uploaded, or the upload was "
                "interrupted. An interrupted upload cannot be continued here."
            )

            if st.button("Discard this upload"):
                api_client.discard_solar_report(report_id)
                st.rerun()

        else:
            st.info(
                f"The report is {report['status'].lower()}. "
                "It can be previewed when it is completed."
            )
    except ApiError as error:
        st.error(str(error))


def display_solar_table(reports):

    if not reports:
        st.info("No reports found.")
        return

    action_bar(
        reports,
        "solar",
        api_client.delete_solar_report,
        solar_download_dialog,
    )

    for column, header in zip(st.columns(COL_WEIGHTS), HEADERS):
        column.markdown(f"**{header}**")

    status_placeholders = {}

    for report in reports:

        check, name, site, drone, uav, time, status = st.columns(COL_WEIGHTS)

        check.checkbox(
            "select",
            key=checkbox_key("solar", report["id"]),
            label_visibility="collapsed",
        )

        if name.button(
            report["report_name"],
            key=f"solar_open_{report['id']}",
            use_container_width=True,
        ):
            # Open on the report, not on a retry form left open earlier.
            st.session_state.solar_retry = None
            solar_report_dialog(report["id"])

        # text(), because these were typed by users and are not Markdown
        site.text(report["inspection_site"])
        drone.text(report["drone_model"])
        uav.text(report["uav_id"])
        time.text(
            datetime.fromisoformat(report["inspection_datetime"])
            .strftime("%Y-%m-%d %H:%M:%S")
        )
        status_placeholders[report["id"]] = status.empty()

    refresh_statuses(api_client.get_solar_statuses, status_placeholders)
