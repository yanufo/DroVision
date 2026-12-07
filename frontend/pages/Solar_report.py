import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.filters import render_solar_filter
from frontend.components.solar_table import display_solar_table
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
