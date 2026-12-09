import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.filters import render_row_filter
from frontend.components.notifications import OPEN_REPORT_KEY
from frontend.components.report_table import display_table, open_row_report
from frontend.components.row_upload import new_row_report_dialog

st.title("Right-of-Way Inspection")

if st.button("➕ New Report", type="primary", use_container_width=True):
    new_row_report_dialog()

try:
    # The unfiltered list provides the choices in the filter panel.
    filters = render_row_filter(api_client.list_row_reports())
    reports = api_client.list_row_reports(filters)
except ApiError as error:
    st.error(str(error))
    st.stop()

display_table(reports)

# A notification in the sidebar asked to open one of these reports.
request = st.session_state.pop(OPEN_REPORT_KEY, None)
if request and request[0] == "row":
    open_row_report(request[1])
