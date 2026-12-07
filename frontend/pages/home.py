import streamlit as st

from frontend.components.drone_model import display_3d_drone
# from frontend.components.usagi_model import display_3d_usagi

# ============================================================
# Choose the inspection type
# ============================================================
st.title("Inspection Report Generation")

st.write("Which inspection are you interested in?")

row_column, solar_column = st.columns(2)

with row_column.container(border=True):
    st.subheader("⚡️ Right-of-Way Inspection")
    st.write("Check the clearance around power lines from a drone video.")
    if st.button("Open Right-of-Way", type="primary", use_container_width=True):
        st.switch_page("pages/Row_report.py")

with solar_column.container(border=True):
    st.subheader("☀️ Solar Panel Inspection")
    st.write("Inspect solar panels with mapping and thermal images.")
    if st.button("Open Solar Panel", type="primary", use_container_width=True):
        st.switch_page("pages/Solar_report.py")

# ============================================================
# 3D Drone Viewer
# ============================================================

display_3d_drone()


# ============================================================
# 3D King Usagi Viewer
# ============================================================

# display_3d_usagi()

