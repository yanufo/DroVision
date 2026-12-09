import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.filters import render_solar_filter
from frontend.components.notifications import OPEN_REPORT_KEY
from frontend.components.solar_table import display_solar_table, solar_report_dialog
from frontend.components.solar_upload import new_solar_report_dialog

st.title("Solar Panel Inspection")

if st.button("➕ New Report", type="primary", use_container_width=True):
    new_solar_report_dialog()

try:
    # The unfiltered list provides the choices in the filter panel.
    filters = render_solar_filter(api_client.list_solar_reports())
    reports = api_client.list_solar_reports(filters)
except ApiError as error:
    st.error(str(error))
    st.stop()

display_solar_table(reports)

# A notification in the sidebar asked to open one of these reports.
request = st.session_state.pop(OPEN_REPORT_KEY, None)
if request and request[0] == "solar":
    solar_report_dialog(request[1])
