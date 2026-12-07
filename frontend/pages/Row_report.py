import streamlit as st
import pandas as pd

from backend import report_service
from frontend.components.filters import filter_reports, render_filter
from frontend.components.report_table import display_table

# ============================================================
# Hide Streamlit Deploy button
# ============================================================

st.markdown("""
<style>
[data-testid="stAppDeployButton"] {
    display: none;
}
</style>
""", unsafe_allow_html=True)

# --------------------------------------------------
# Load reports
# --------------------------------------------------

df = pd.DataFrame(report_service.list_reports())


# --------------------------------------------------
# Get UAV IDs
# --------------------------------------------------

if not df.empty and "uav_id" in df.columns:

    uav_ids = sorted(
        df["uav_id"]
        .dropna()
        .unique()
        .tolist()
    )

else:

    uav_ids = []


# --------------------------------------------------
# Filters
# --------------------------------------------------

(
    uavids_selection,
    status_selection,
    date_selection,
    clearance_selection,
    sorting_selection,
    order_selection,
) = render_filter(uav_ids)


# --------------------------------------------------
# Filter reports
# --------------------------------------------------

filtered_df = filter_reports(
    df,
    uavids_selection,
    status_selection,
    date_selection,
    clearance_selection,
    sorting_selection,
    order_selection,
)


# --------------------------------------------------
# Display filtered reports
# --------------------------------------------------

display_table(filtered_df)
