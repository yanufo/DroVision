import base64

import streamlit as st
import streamlit.components.v1 as components

from frontend import api_client
from frontend.api_client import ApiError


def format_mmss(seconds: int) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


def inject_preview_drawer_css():

    st.markdown(
        """
        <style>
        div[data-testid="stDialog"] {
            align-items: stretch !important;
            justify-content: flex-end !important;
        }f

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

        <script>

        function seekVideo(seconds) {{

            const video =
                document.getElementById("videoPlayer");

            video.currentTime = seconds;
            video.play();

        }}

        </script>

    </body>

    </html>
    """

    components.html(
        html,
        height=500,
        scrolling=True,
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

    st.caption(report["filename"])

    tab_report, tab_video, tab_video_debug = st.tabs(
        ["📄 Report", "🎬 Processed Video", "🎬 Debug Video"]
    )

    with tab_report:

        html_bytes = files["report"]

        if html_bytes is not None:

            html_content = html_bytes.decode(
                "utf-8",
                errors="replace",
            )

            theme = st.get_option("theme.base")

            if theme == "dark":
                preview_css = """
                <style>
                    body {
                        color: #f1f1f1 !important;
                        background-color: #1e1e1e !important;
                    }

                    p, div, span, td, th, li {
                        color: #f1f1f1 !important;
                    }

                    h1, h2, h3, h4, h5, h6 {
                        color: #ffffff !important;
                    }
                </style>
                """
            else:
                preview_css = """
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

            html_content = html_content.replace(
                "</head>",
                preview_css + "</head>",
                1,
            )

            components.html(
                html_content,
                height=550,
                scrolling=True,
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
                "⬇ Download video",
                data=video_bytes,
                file_name=report["filename"] + ".mp4",
                mime="video/mp4",
                key=f"dl__bug_video_{report_id}",
            )

        else:
            st.warning("Processed video file not found.")
