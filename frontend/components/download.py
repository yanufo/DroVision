import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError


def warn_missing_files(missing_files):

    if missing_files:
        st.warning(
            "The following files could not be found:\n\n"
            + "\n".join(f"- {f}" for f in missing_files)
        )


def download_single_file(report, kind, extension, label, mime, key, missing_label):

    filename = report["filename"]
    data = api_client.get_row_file(report["id"], kind)

    if data is None:
        st.warning(f"{missing_label} not found: {filename}.{extension}")
        return

    st.download_button(
        label=label,
        data=data,
        file_name=f"{filename}.{extension}",
        mime=mime,
        use_container_width=True,
        type="primary",
        key=key,
    )


def download_zip(reports, kinds, label, zip_filename, key):

    zip_bytes, missing_files = api_client.get_row_archive(
        [report["id"] for report in reports],
        kinds,
    )

    warn_missing_files(missing_files)

    st.download_button(
        label=label,
        data=zip_bytes,
        file_name=zip_filename,
        mime="application/zip",
        use_container_width=True,
        type="primary",
        key=key,
    )


@st.dialog("Download RoW Reports")
def download_dialog(selected_reports):

    st.write(
        f"Download options for **{len(selected_reports)} report(s)**."
    )

    st.write("**Selected files:**")

    for report in selected_reports:
        st.text(f"- {report['report_name']} ({report['filename']})")

    download_type = st.radio(
        "What would you like to download?",
        [
            "Videos",
            "HTML Reports",
            "Videos + HTML Reports",
        ],
        key="download_type",
    )

    try:
        show_download_button(selected_reports, download_type)
    except ApiError as error:
        st.error(str(error))


def show_download_button(selected_reports, download_type):

    # ==================================================
    # SINGLE REPORT
    # ==================================================

    if len(selected_reports) == 1:

        report = selected_reports[0]

        if download_type == "Videos":
            download_single_file(
                report,
                "video",
                "mp4",
                label="⬇ Download Video",
                mime="video/mp4",
                key="download_single_video",
                missing_label="Video",
            )

        elif download_type == "HTML Reports":
            download_single_file(
                report,
                "report",
                "html",
                label="⬇ Download HTML Report",
                mime="text/html",
                key="download_single_html",
                missing_label="HTML report",
            )

        else:
            download_zip(
                selected_reports,
                ["video", "report"],
                label="⬇ Download Report",
                zip_filename=report["filename"] + ".zip",
                key="download_single_both",
            )

        return

    # ==================================================
    # MULTIPLE REPORTS
    # ==================================================

    kinds, zip_filename = {
        "Videos": (["video"], "videos.zip"),
        "HTML Reports": (["report"], "html_reports.zip"),
        "Videos + HTML Reports": (["video", "report"], "reports.zip"),
    }[download_type]

    download_zip(
        selected_reports,
        kinds,
        label=f"⬇ Download {zip_filename}",
        zip_filename=zip_filename,
        key="download_multiple",
    )


# ==================================================
# SOLAR
# ==================================================

@st.dialog("Download Solar Reports")
def solar_download_dialog(selected_reports):
    """Solar has only HTML reports."""

    st.write(f"HTML reports of **{len(selected_reports)} report(s)**:")

    for report in selected_reports:
        st.text(f"- {report['report_name']}")

    try:
        if len(selected_reports) == 1:
            report = selected_reports[0]
            data = api_client.get_solar_html(report["id"])

            if data is None:
                st.warning(f"HTML report not found: {report['report_name']}.html")
                return

            st.download_button(
                "⬇ Download HTML Report",
                data=data,
                file_name=f"{report['report_name']}.html",
                mime="text/html",
                use_container_width=True,
                type="primary",
                key="solar_download_single",
            )
            return

        zip_bytes, missing_files = api_client.get_solar_archive(
            [report["id"] for report in selected_reports]
        )
        warn_missing_files(missing_files)

        st.download_button(
            "⬇ Download solar_reports.zip",
            data=zip_bytes,
            file_name="solar_reports.zip",
            mime="application/zip",
            use_container_width=True,
            type="primary",
            key="solar_download_multiple",
        )
    except ApiError as error:
        st.error(str(error))
