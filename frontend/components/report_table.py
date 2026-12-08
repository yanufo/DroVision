from datetime import datetime

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.download import download_dialog
from frontend.components.preview import preview_dialog
from frontend.components.report_actions import action_bar, checkbox_key
from frontend.components.status import refresh_statuses

COL_WEIGHTS = [1, 4, 2, 2, 3, 2, 2]


def display_table(reports):

    if reports:

        action_bar(
            reports,
            "row",
            api_client.delete_row_report,
            download_dialog,
        )

        # ==================================================
        # TABLE HEADER
        # ==================================================

        (
            h_check,
            h_name,
            h_drone,
            h_uav,
            h_time,
            h_safe,
            h_status,
        ) = st.columns(COL_WEIGHTS)

        h_check.markdown("**Select**")
        h_name.markdown("**Report Name**")
        h_drone.markdown("**Drone Model**")
        h_uav.markdown("**UAV ID**")
        h_time.markdown("**Inspection Date Time**")
        h_safe.markdown(
            "**Safe Clearance Distance (m)**"
        )
        h_status.markdown("**Status**")

        # ==================================================
        # STATUS PLACEHOLDERS
        # ==================================================

        status_placeholders = {}

        # ==================================================
        # TABLE ROWS
        # ==================================================

        for report in reports:

            rid = report["id"]

            (
                c_check,
                c_name,
                c_drone,
                c_uav,
                c_time,
                c_safe,
                c_status,
            ) = st.columns(COL_WEIGHTS)

            # ----------------------------------
            # Checkbox
            # ----------------------------------

            c_check.checkbox(
                "select",
                key=checkbox_key("row", rid),
                label_visibility="collapsed",
            )

            # ----------------------------------
            # Report name / Preview
            # ----------------------------------

            clicked = c_name.button(
                report["report_name"],
                key=f"btn_{rid}",
                # The pipeline still uses the generated filename.
                help=f"File: {report['filename']}",
                use_container_width=True,
            )

            if clicked:

                try:
                    latest_report = api_client.get_row_report(rid)
                except ApiError as error:
                    st.error(str(error))
                    st.stop()

                if latest_report["status"] == "Completed":

                    preview_dialog(rid)

                elif latest_report["status"] == "Failed":

                    st.error(
                        latest_report["error_message"]
                        or "Processing failed."
                    )

                else:

                    st.warning(
                        f"Report is currently "
                        f"{latest_report['status']}."
                    )

            # ----------------------------------
            # Drone model and UAV
            # ----------------------------------

            c_drone.text(report["drone_model"])
            c_uav.text(report["uav_id"])

            # ----------------------------------
            # Date
            # ----------------------------------

            inspection_time = datetime.fromisoformat(
                report["inspection_datetime"]
            )

            c_time.markdown(
                inspection_time.strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            )

            # ----------------------------------
            # Clearance
            # ----------------------------------

            c_safe.markdown(
                str(
                    report[
                        "safe_clearance_distance"
                    ]
                )
            )

            # ----------------------------------
            # Status
            # ----------------------------------

            with c_status:

                status_placeholders[rid] = (
                    st.empty()
                )

        # ==================================================
        # REFRESH STATUSES
        # ==================================================

        refresh_statuses(
            api_client.get_row_statuses,
            status_placeholders,
        )
    else:
        st.info("No reports found.")
