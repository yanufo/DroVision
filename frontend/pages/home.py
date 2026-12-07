import streamlit as st

from frontend.components.drone_model import display_3d_drone
from frontend.components.upload import show_new_report
# from frontend.components.usagi_model import display_3d_usagi

# ============================================================
# Hide Streamlit Deploy button
# ============================================================
# region Hide Deploy Button
st.markdown("""
<style>
[data-testid="stAppDeployButton"] {
    display: none;
}
</style>
""", unsafe_allow_html=True)

# endregion

# ============================================================
# New Report
# ============================================================
# region New Report
st.title("Inspection Report Generation")

show_new_report()

# endregion

# ============================================================
# 3D Drone Viewer
# ============================================================

display_3d_drone()


# ============================================================
# 3D King Usagi Viewer
# ============================================================

# display_3d_usagi()

