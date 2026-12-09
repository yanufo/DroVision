import streamlit as st

from frontend.components.notifications import notification_bell
from frontend.paths import IMAGES_DIR

is_dark = st.context.theme.type == "dark"

LOGO_FULL = (
    IMAGES_DIR / "logo_full_dark.png"
    if is_dark
    else IMAGES_DIR / "logo_full_light.png"
)

LOGO_ICON = (
    IMAGES_DIR / "logo_icon_dark.png"
    if is_dark
    else IMAGES_DIR / "logo_icon_light.png"
)

st.logo(LOGO_FULL, icon_image=LOGO_ICON)

st.set_page_config(
    page_title="DroVision",
    page_icon="🛩️",
    layout="wide",
)

# Hide the Streamlit Deploy button
st.markdown("""
<style>
[data-testid="stAppDeployButton"] {
    display: none;
}
</style>
""", unsafe_allow_html=True)



home = st.Page(
    "pages/home.py",
    title="Home",
    icon="🏠",
)

row_reports = st.Page(
    "pages/Row_report.py",
    title="Right-of-Way Reports",
    icon="⚡️",
)

solar_reports = st.Page(
    "pages/Solar_report.py",
    title="Solar Panel Reports",
    icon="☀️",
)


pg = st.navigation([
    home,
    row_reports,
    solar_reports,
])

# Every page: finished and failed reports
with st.sidebar:
    notification_bell()

# App's version number
__version__ = "0.2.0"
st.sidebar.caption(f"Version {__version__}")

pg.run()
