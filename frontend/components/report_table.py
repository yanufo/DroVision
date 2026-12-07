import pandas as pd
import streamlit as st

from backend import report_service
from frontend.components.download import download_dialog
from frontend.components.preview import preview_dialog

STATUS_COLORS = {
    "Queued": "#1E88E5",
    "Processing": "#FB8C00",
    "Completed": "#43A047",
    "Failed": "#E53935",
}
COL_WEIGHTS = [1,6,2,3,3,1]


def status_badge_html(status):

    color = STATUS_COLORS.get(
        status,
        "#757575",
    )

    return (
        f'<span style="'
        f'background-color:{color}; '
        f'color:white; '
        f'padding:3px 12px; '
        f'border-radius:12px; '
        f'font-size:0.85em; '
        f'font-weight:600; '
        f'white-space:nowrap;">'
        f'{status}'
        f'</span>'
    )


@st.fragment(run_every=5)
def refresh_statuses(report_ids, status_placeholders):

    status_map = report_service.get_statuses(report_ids)

    for rid, placeholder in status_placeholders.items():

        status = status_map.get(rid)

        if status is not None:
            placeholder.markdown(
                status_badge_html(status),
                unsafe_allow_html=True,
            )


def get_selected_visible_ids(df):
    """
    Return IDs of reports that are currently visible
    and whose checkbox is selected.
    """

    selected_ids = []

    for rid in df["id"].tolist():

        if st.session_state.get(
            f"chk_{rid}",
            False,
        ):
            selected_ids.append(rid)

    return selected_ids


def display_table(df):

    # ==================================================
    # VISIBLE REPORT IDS
    # ==================================================
    if not df.empty:
        visible_ids = df["id"].tolist()

        completed_ids = df.loc[df["status"] == "Completed","id",].tolist()

        # ==================================================
        # ACTION BAR
        # ==================================================

        selected_visible_ids = get_selected_visible_ids(df)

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

            selected_visible_ids = get_selected_visible_ids(df)

            if selected_visible_ids:

                selected_reports = df[
                    df["id"].isin(selected_visible_ids)
                ].to_dict("records")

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

            ids_to_delete = get_selected_visible_ids(df)

            if not ids_to_delete:

                st.warning(
                    "No reports are selected."
                )

            else:

                for report_id in ids_to_delete:

                    report_service.delete_report(report_id)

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

        for _, report in df.iterrows():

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

                latest_report = report_service.get_report(
                    rid
                )

                if latest_report is None:

                    st.error(
                        "Report not found."
                    )

                elif latest_report["status"] == "Completed":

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

            inspection_time = pd.to_datetime(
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
            visible_ids,
            status_placeholders,
        )
    else:
        st.write("")
