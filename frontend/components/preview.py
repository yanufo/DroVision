import base64
from html.parser import HTMLParser

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError


def inject_preview_drawer_css():

    st.markdown(
        """
        <style>
        div[data-testid="stDialog"] {
            align-items: stretch !important;
            justify-content: flex-end !important;
        }

        div[data-testid="stDialog"] > div {
            width: 66vw !important;
            max-width: 66vw !important;
            height: 100vh !important;
            max-height: 100vh !important;
            margin: 0 !important;
            border-radius: 0 !important;
            animation: rowPreviewSlideIn 0.22s ease-out;
        }

        @keyframes rowPreviewSlideIn {
            from {
                transform: translateX(100%);
            }

            to {
                transform: translateX(0);
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# Reports are always shown as a white page with dark text, also when the app
# is in dark mode, so that the text keeps enough contrast.
REPORT_CSS = """
<style>
    body {
        color: #222222 !important;
        background-color: #ffffff !important;
    }

    p, div, span, td, th, li {
        color: #222222 !important;
    }

    h1, h2, h3, h4, h5, h6 {
        color: #222222 !important;
    }
</style>
"""


def themed_html(html_bytes):
    """Decode an HTML report and show it on a white page in either app theme.

    Shared by the Right-of-Way and Solar previews.
    """
    html = html_bytes.decode("utf-8", errors="replace")

    if "</head>" in html:
        return html.replace("</head>", REPORT_CSS + "</head>", 1)

    return REPORT_CSS + html


class _ContentFinder(HTMLParser):
    """Looks for content other than the page's head, headings and table
    headers."""

    SKIPPED = {"head", "title", "style", "script",
               "h1", "h2", "h3", "h4", "h5", "h6", "th", "caption"}
    CONTENT = {"img", "video", "svg", "canvas", "iframe", "td", "li"}

    def __init__(self):
        super().__init__()
        self.skipping = 0
        self.found = False

    def handle_starttag(self, tag, attrs):
        if tag in self.CONTENT:
            self.found = True
        elif tag in self.SKIPPED:
            self.skipping += 1

    def handle_startendtag(self, tag, attrs):
        if tag in self.CONTENT:
            self.found = True

    def handle_endtag(self, tag):
        if tag in self.SKIPPED and self.skipping:
            self.skipping -= 1

    def handle_data(self, data):
        if not self.skipping and data.strip():
            self.found = True


def report_is_empty(html_bytes):
    """True when a report has nothing but a title or headings, which is how
    a Right-of-Way report without violations comes out."""
    finder = _ContentFinder()
    finder.feed(html_bytes.decode("utf-8", errors="replace"))
    finder.close()
    return not finder.found


def video_player(video_bytes):

    video_b64 = base64.b64encode(video_bytes).decode()

    html = f"""
    <!DOCTYPE html>

    <html>

    <body>

        <video
            id="videoPlayer"
            controls
            width="100%"
            style="max-height:500px;"
        >

            <source
                src="data:video/mp4;base64,{video_b64}"
                type="video/mp4"
            >

        </video>

    </body>

    </html>
    """

    st.iframe(
        html,
        height=500,
    )


@st.dialog("Preview", width="large")
def preview_dialog(report_id):

    inject_preview_drawer_css()

    try:
        report = api_client.get_row_report(report_id)
        files = {
            kind: api_client.get_row_file(report_id, kind)
            for kind in ("report", "video", "debug")
        }
    except ApiError as error:
        st.error(str(error))
        return

    st.caption(
        f"{report['report_name']} · {report['drone_model']} · "
        f"UAV {report['uav_id']} · file {report['filename']}"
    )

    tab_report, tab_video, tab_video_debug = st.tabs(
        ["📄 Report", "🎬 Processed Video", "🎬 Debug Video"]
    )

    with tab_report:

        html_bytes = files["report"]

        if html_bytes is not None:

            if report_is_empty(html_bytes):
                st.success("No violations observed.")
            else:
                st.iframe(
                    themed_html(html_bytes),
                    height=550,
                )

            st.download_button(
                "⬇ Download report",
                data=html_bytes,
                file_name=report["filename"] + ".html",
                mime="text/html",
                key=f"dl_report_{report_id}",
            )

        else:

            st.warning(
                "Report HTML file not found."
            )

    with tab_video:

        video_bytes = files["video"]

        if video_bytes is not None:

            video_player(video_bytes)

            st.download_button(
                "⬇ Download video",
                data=video_bytes,
                file_name=report["filename"] + ".mp4",
                mime="video/mp4",
                key=f"dl_video_{report_id}",
            )

        else:
            st.warning("Processed video file not found.")

    with tab_video_debug:

        video_bytes = files["debug"]

        if video_bytes is not None:

            video_player(video_bytes)

            st.download_button(
                "⬇ Download debug video",
                data=video_bytes,
                file_name=report["filename"] + "_debug.mp4",
                mime="video/mp4",
                key=f"dl_debug_video_{report_id}",
            )

        else:
            st.warning("Debug video file not found.")
