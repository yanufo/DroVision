from datetime import datetime

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.download import download_dialog
from frontend.components.preview import preview_dialog
from frontend.components.status import refresh_statuses

COL_WEIGHTS = [1,6,2,3,3,1]


def get_selected_visible_ids(reports):
    """
    Return IDs of reports that are currently visible
    and whose checkbox is selected.
    """

    selected_ids = []

    for rid in [report["id"] for report in reports]:

        if st.session_state.get(
            f"chk_{rid}",
            False,
        ):
            selected_ids.append(rid)

    return selected_ids


def display_table(reports):

    # ==================================================
    # VISIBLE REPORT IDS
    # ==================================================
    if reports:
        visible_ids = [report["id"] for report in reports]

        completed_ids = [
            report["id"]
            for report in reports
            if report["status"] == "Completed"
        ]

        # ==================================================
        # ACTION BAR
        # ==================================================

        selected_visible_ids = get_selected_visible_ids(reports)

        col1, col2, col3, col4 = st.columns(4)

        with col1:
            select_all_report = st.button(
                "Select All",
                key="select_all_report",
                use_container_width=True,
            )

        with col2:
            clear_all_report = st.button(
                "Clear All",
                key="clear_all_report",
                use_container_width=True,
            )

        with col3:
            download = st.button(
                "Download",
                key="download_report",
                use_container_width=True,
                disabled=not selected_visible_ids,
            )

        with col4:
            delete_all_report = st.button(
                "Delete",
                key="delete_all_report",
                type="secondary",
                use_container_width=True,
                disabled=not selected_visible_ids,
            )

        # ==================================================
        # SELECT ALL
        # ==================================================

        if select_all_report:

            for rid in completed_ids:

                st.session_state[
                    f"chk_{rid}"
                ] = True

            st.rerun()

        # ==================================================
        # CLEAR ALL
        # ==================================================

        if clear_all_report:

            for rid in visible_ids:

                st.session_state[
                    f"chk_{rid}"
                ] = False

            st.rerun()

        # ==================================================
        # DOWNLOAD
        # ==================================================

        if download:

            selected_visible_ids = get_selected_visible_ids(reports)

            if selected_visible_ids:

                selected_reports = [
                    report
                    for report in reports
                    if report["id"] in selected_visible_ids
                ]

                download_dialog(
                    selected_reports
                )

            else:

                st.warning(
                    "Please select at least one report."
                )
        # ==================================================
        # DELETE
        # ==================================================

        if delete_all_report:

            ids_to_delete = get_selected_visible_ids(reports)

            if not ids_to_delete:

                st.warning(
                    "No reports are selected."
                )

            else:

                for report_id in ids_to_delete:

                    try:
                        api_client.delete_row_report(report_id)
                    except ApiError as error:
                        st.error(str(error))
                        st.stop()

                    # ----------------------------------
                    # Remove selection state
                    # ----------------------------------
                    st.session_state.pop(
                        f"chk_{report_id}",
                        None,
                    )

                st.rerun()

        # ==================================================
        # TABLE HEADER
        # ==================================================

        (
            h_check,
            h_name,
            h_uav,
            h_time,
            h_safe,
            h_status,
        ) = st.columns(COL_WEIGHTS)

        h_check.markdown("**Select**")
        h_name.markdown("**Filename**")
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
                key=f"chk_{rid}",
                label_visibility="collapsed",
            )

            # ----------------------------------
            # Filename / Preview
            # ----------------------------------

            clicked = c_name.button(
                report["filename"],
                key=f"btn_{rid}",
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

                else:

                    st.warning(
                        f"Report is currently "
                        f"{latest_report['status']}."
                    )

            # ----------------------------------
            # UAV
            # ----------------------------------

            c_uav.markdown(
                str(report["uav_id"])
            )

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
