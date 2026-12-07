from datetime import datetime

import streamlit as st
import streamlit.components.v1 as components

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.preview import inject_preview_drawer_css
from frontend.components.status import refresh_statuses

COL_WEIGHTS = [4, 4, 2, 2, 3, 2]
HEADERS = [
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

    components.html(
        html.decode("utf-8", errors="replace"),
        height=650,
        scrolling=True,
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
        st.caption(report["report_name"])

        if report["status"] == "Completed":
            inject_preview_drawer_css()
            show_html_report(report)

        elif report["status"] == "Failed":
            st.error(report["error_message"] or "Processing failed.")

            if st.button("Try again", type="primary"):
                api_client.submit_solar_report(report_id)
                st.rerun()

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

    for column, header in zip(st.columns(COL_WEIGHTS), HEADERS):
        column.markdown(f"**{header}**")

    status_placeholders = {}

    for report in reports:

        name, site, drone, uav, time, status = st.columns(COL_WEIGHTS)

        if name.button(
            report["report_name"],
            key=f"solar_open_{report['id']}",
            use_container_width=True,
        ):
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
