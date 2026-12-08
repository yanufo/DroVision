"""Select All / Clear All / Download / Delete above a report list.

Shared by the Right-of-Way and Solar tables. prefix ("row" or "solar") keeps
their checkboxes apart.
"""

import streamlit as st

from frontend.api_client import ApiError


def checkbox_key(prefix, report_id):
    return f"{prefix}_chk_{report_id}"


def selected_reports(reports, prefix):
    """The visible reports whose checkbox is ticked."""
    return [
        report for report in reports
        if st.session_state.get(checkbox_key(prefix, report["id"]), False)
    ]


def _set_all(reports, prefix, value):
    for report in reports:
        st.session_state[checkbox_key(prefix, report["id"])] = value


@st.dialog("Delete reports")
def confirm_delete_dialog(reports, prefix, delete_report):
    """delete_report is the api_client function for the inspection type."""

    st.write(
        f"Delete **{len(reports)} report(s)** and all their files? "
        "Processing that is still running is stopped. This cannot be undone."
    )

    for report in reports:
        st.text(f"- {report['report_name']} ({report['status']})")

    cancel, delete = st.columns(2)

    if cancel.button("Cancel", key=f"{prefix}_delete_cancel", use_container_width=True):
        st.rerun()

    if delete.button(
        "Delete",
        key=f"{prefix}_delete_confirm",
        type="primary",
        use_container_width=True,
    ):
        for report in reports:
            try:
                with st.spinner(f"Deleting {report['report_name']}..."):
                    delete_report(report["id"])
            except ApiError as error:
                st.error(f"{report['report_name']}: {error}")
                return

            st.session_state.pop(checkbox_key(prefix, report["id"]), None)

        st.rerun()


def action_bar(reports, prefix, delete_report, download_dialog):
    """Buttons acting on the ticked reports.

    delete_report deletes one report by ID; download_dialog takes the list of
    selected reports.
    """

    selected = selected_reports(reports, prefix)

    select_all, clear_all, download, delete = st.columns(4)

    select_all.button(
        "Select All",
        key=f"{prefix}_select_all",
        use_container_width=True,
        on_click=_set_all,
        args=(reports, prefix, True),
    )

    clear_all.button(
        "Clear All",
        key=f"{prefix}_clear_all",
        use_container_width=True,
        on_click=_set_all,
        args=(reports, prefix, False),
    )

    if download.button(
        "Download",
        key=f"{prefix}_download",
        use_container_width=True,
        disabled=not selected,
    ):
        download_dialog(selected)

    if delete.button(
        "Delete",
        key=f"{prefix}_delete",
        use_container_width=True,
        disabled=not selected,
    ):
        confirm_delete_dialog(selected, prefix, delete_report)
