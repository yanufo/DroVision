import streamlit as st

from backend import report_service


def warn_missing_files(missing_files):

    if missing_files:
        st.warning(
            "The following files could not be found:\n\n"
            + "\n".join(f"- {f}" for f in missing_files)
        )


def download_single_file(filename, extension, label, mime, key, missing_label):

    data = report_service.get_output_file(filename, extension)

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


def download_zip(filenames, extensions, label, zip_filename, key):

    zip_buffer, missing_files = report_service.build_zip(filenames, extensions)

    warn_missing_files(missing_files)

    st.download_button(
        label=label,
        data=zip_buffer,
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
        st.write(f"- {report['filename']}")

    download_type = st.radio(
        "What would you like to download?",
        [
            "Videos",
            "HTML Reports",
            "Videos + HTML Reports",
        ],
        key="download_type",
    )

    filenames = [report["filename"] for report in selected_reports]

    # ==================================================
    # SINGLE REPORT
    # ==================================================

    if len(filenames) == 1:

        filename = filenames[0]

        if download_type == "Videos":
            download_single_file(
                filename,
                "mp4",
                label="⬇ Download Video",
                mime="video/mp4",
                key="download_single_video",
                missing_label="Video",
            )

        elif download_type == "HTML Reports":
            download_single_file(
                filename,
                "html",
                label="⬇ Download HTML Report",
                mime="text/html",
                key="download_single_html",
                missing_label="HTML report",
            )

        else:
            download_zip(
                filenames,
                ["mp4", "html"],
                label="⬇ Download Report",
                zip_filename=filename + ".zip",
                key="download_single_both",
            )

        return

    # ==================================================
    # MULTIPLE REPORTS
    # ==================================================

    extensions, zip_filename = {
        "Videos": (["mp4"], "videos.zip"),
        "HTML Reports": (["html"], "html_reports.zip"),
        "Videos + HTML Reports": (["mp4", "html"], "reports.zip"),
    }[download_type]

    download_zip(
        filenames,
        extensions,
        label=f"⬇ Download {zip_filename}",
        zip_filename=zip_filename,
        key="download_multiple",
    )
