"""The form for a new Solar report, and for retrying a Failed one.

It decides nothing about the files: the server says which types each folder
takes (upload_limits) and what is wrong (POST /solar/reports/check). The form
shows the answers. See docs/api.md, "Solar", for the order of the requests.
"""

from datetime import datetime, timedelta
from pathlib import PurePosixPath

import streamlit as st

from frontend import api_client
from frontend.api_client import ApiError
from frontend.components.confirm import (
    failed_to_start,
    go_to_review,
    md,
    review,
    reviewing,
    when,
)
from frontend.components.drone_select import drone_model_select
from frontend.components.gps import capture_range
from frontend.components.gps import locations as gps_locations
from frontend.components.prefill import prefill_datetime
from frontend.components.storage_check import (
    GB,
    check_storage_again,
    format_size,
    storage_notice,
    storage_text,
)
from frontend.components.upload_check import (
    check_failed,
    check_solar,
    form_settings,
    picker_types,
    problems_for,
    show_problems,
    show_warnings,
    types_text,
)

# Images per request. Small, so that the progress bar moves.
BATCH_SIZE = 5


# The uploader lists every file of a folder as a chip. Inside the image
# section, show one summary line per folder instead. Also hide Streamlit's
# "2GB per file" line: the limit that matters here is per folder.
#
# Streamlit has no option for the texts of a folder picker, so CSS also
# replaces "Upload directories" on the button and "Drag and drop directories
# here" shown while dragging. The selectors follow Streamlit 1.61's DOM; if an
# upgrade changes it, Streamlit's own wording comes back and nothing breaks.
UPLOADER_CSS = """
<style>
.st-key-solar_folders [data-testid="stFileChips"],
.st-key-solar_folders [data-testid="stFileUploaderDropzoneInstructions"],
.st-key-solar_folders [data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"] p {
    display: none;
}
.st-key-solar_folders [data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"]::after {
    content: "Upload folder";
}
.st-key-solar_folders [data-testid="stFileUploaderDropzoneInput"] + div > span {
    font-size: 0;
}
.st-key-solar_folders [data-testid="stFileUploaderDropzoneInput"] + div > span::after {
    content: "Drag and drop a folder here";
    font-size: 0.875rem;
}
</style>
"""


def datasets_labels():
    """{dataset: label} in the order of the form, as the server names them."""
    return form_settings()["solar_datasets"]


def limit_text(limit):
    """E.g. "2 GB"."""
    return f"{limit / GB:g} GB"


def accepted_types(settings, dataset, drone_model):
    """The extensions the server accepts for a dataset of this drone model."""
    return settings["solar_file_types"].get(drone_model, {}).get(dataset, [])


def all_types(settings):
    """Every extension any Solar folder accepts. The picker offers these, and
    the check explains files of the wrong kind for the chosen drone, which
    Streamlit would otherwise drop without a word."""
    return picker_types(
        t
        for datasets in settings["solar_file_types"].values()
        for types in datasets.values()
        for t in types
    ) or None


def plain_name(upload):
    """Files from a folder upload may be called "folder/image.jpg"."""
    return PurePosixPath(upload.name.replace("\\", "/")).name


def folder_names(uploads):
    """The top folders the files came from, e.g. {"mapping"}."""
    names = set()
    for upload in uploads:
        parts = PurePosixPath(upload.name.replace("\\", "/")).parts
        names.add(parts[0] if len(parts) > 1 else "")
    return sorted(name for name in names if name)


def manifest(uploads):
    """[(name, size)] of a folder's files, as the check expects them."""
    return [(plain_name(upload), upload.size) for upload in uploads]


def folder_uploader(dataset, label, fk, settings, drone_model):
    """A folder picker that shows a one-line summary instead of every file.

    Returns (uploads, slot): slot is where the summary goes once the server
    has checked the folder, or None if no folder was chosen.
    """

    clears = st.session_state.setdefault("solar_folder_clears", {})
    clear_id = f"{dataset}_{fk}"
    key = f"solar_{dataset}_{fk}_{clears.get(clear_id, 0)}"

    uploads = st.file_uploader(
        label,
        type=all_types(settings),
        accept_multiple_files="directory",
        key=key,
    )

    accepted = accepted_types(settings, dataset, drone_model)
    st.caption(
        "Drag and drop a folder, or click Upload folder. "
        f"Max {limit_text(settings['solar_max_folder_size'])} per folder"
        + (f" · {types_text(accepted)}" if accepted else "")
    )

    if not uploads:
        return uploads, None

    summary, clear = st.columns([5, 1], vertical_alignment="center")
    # A new key empties the uploader. A callback, because st.rerun()
    # would close the dialog.
    clear.button(
        "Clear",
        key=f"clear_{key}",
        use_container_width=True,
        on_click=clears.__setitem__,
        args=(clear_id, clears.get(clear_id, 0) + 1),
    )
    return uploads, summary.empty()


def show_summary(slot, uploads, problems):
    """📁 folder · 12 files · 30 MB, in red with the server's word if it is wrong."""
    folders = ", ".join(folder_names(uploads)) or "selected folder"
    total = sum(upload.size for upload in uploads)
    line = f"📁 {folders} · {len(uploads)} files · {format_size(total)}"

    if problems:
        slot.error(f"{line}\n\n" + "\n\n".join(problems))
    else:
        slot.text(line)


def upload_datasets(report_id, datasets):
    """Upload {dataset: uploads} in batches, with a progress bar. Raises ApiError."""

    total = sum(len(uploads) for uploads in datasets.values())
    sent = 0
    progress = st.progress(0.0, "Uploading. Please keep this window open.")

    for dataset, uploads in datasets.items():
        for start in range(0, len(uploads), BATCH_SIZE):
            batch = uploads[start:start + BATCH_SIZE]
            api_client.upload_solar_files(
                report_id,
                dataset,
                [(plain_name(upload), upload) for upload in batch],
            )
            sent += len(batch)
            progress.progress(sent / total, f"Uploaded {sent} of {total} files")


def send_report(parameters, datasets):
    """Create, upload and submit. Raises ApiError."""

    report_id = api_client.create_solar_report(**parameters)

    try:
        upload_datasets(report_id, datasets)
        api_client.submit_solar_report(
            report_id,
            {dataset: len(uploads) for dataset, uploads in datasets.items()},
        )
    except ApiError as error:
        if error.code == "pipeline_error":
            raise ApiError(
                f"{error} The images are saved. Open the report in the list "
                "to try again.",
                error.code,
            ) from error

        # Free the report name. The server refuses if it was submitted after all.
        try:
            api_client.discard_solar_report(report_id)
        except ApiError:
            pass
        raise


def resend_report(report_id, parameters, datasets, uploaded):
    """Retry a Failed report with changed information and images. Raises ApiError.

    datasets: {dataset: new uploads} replacing the uploaded images of those
    datasets. uploaded: the server's summary from get_solar_files(). On an
    error the report stays Failed, so the user can correct it and try again.
    """

    api_client.update_solar_report(report_id, **parameters)

    for dataset in datasets:
        api_client.clear_solar_dataset(report_id, dataset)

    if datasets:
        upload_datasets(report_id, datasets)

    api_client.submit_solar_report(
        report_id,
        {
            dataset: len(datasets[dataset]) if dataset in datasets
            else uploaded[dataset]["file_count"]
            for dataset in datasets_labels()
        },
    )


# ==================================================
# RETRY STATE
# ==================================================
# solar_table.py shows the form in place of a Failed report's error when
# st.session_state.solar_retry is that report's ID. Each attempt gets fresh
# widget keys, so a closed form does not come back with old values.

def start_retry(report_id):
    st.session_state.solar_retry = report_id


def close_retry():
    st.session_state.solar_retry = None
    st.session_state.solar_retry_round = st.session_state.get("solar_retry_round", 0) + 1


def uploaded_dataset(dataset, label, summary, replaced, fk):
    """The images already on the server, with a button to replace them."""

    st.markdown(label)
    line, replace = st.columns([5, 1], vertical_alignment="center")
    line.text(
        f"📁 {summary['file_count']} files · "
        f"{format_size(summary['total_size'])} · uploaded"
    )
    replace.button(
        "Replace",
        key=f"replace_{dataset}_{fk}",
        use_container_width=True,
        on_click=replaced.add,
        args=(dataset,),
    )


# ==================================================
# SUMMARY BEFORE PROCESSING
# ==================================================

def _range_text(span):
    """"08 Oct 2026 14:05 to 14:40", or the full date on both sides."""
    if span is None:
        return "no capture time in the images"
    first, last = span
    if first.date() == last.date():
        return f"{when(first)} to {last:%H:%M}"
    return f"{when(first)} to {when(last)}"


def solar_summary(parameters, inspection_dt, datasets, uploaded, warnings,
                  sizes, cache_key):
    """What is about to be processed, so a mistake stands out.

    datasets: {dataset: new uploads or None}; a retry's datasets that keep
    their images are not in it, and uploaded has their summary.
    """

    st.markdown(
        f"**Report** {md(parameters['report_name'])}  \n"
        f"**Drone model** {md(parameters['drone_model'])}  \n"
        f"**Inspection site** {md(parameters['inspection_site'])}  \n"
        f"**UAV ID** {md(parameters['uav_id'])}  \n"
        f"**Inspection date/time** {when(inspection_dt)}"
    )

    rows = ["| Folder | Chosen | Files | Size | Images taken |", "|---|---|---|---|---|"]
    counts = {}
    for dataset, label in datasets_labels().items():
        uploads = datasets.get(dataset)
        if uploads:
            counts[dataset] = len(uploads)
            rows.append(
                f"| {label} | {md(', '.join(folder_names(uploads)))} "
                f"| {len(uploads)} | {format_size(sum(u.size for u in uploads))} "
                f"| {_range_text(capture_range(uploads, cache_key))} |"
            )
        elif uploaded and dataset not in datasets:
            kept = uploaded[dataset]
            counts[dataset] = kept["file_count"]
            rows.append(
                f"| {label} | uploaded earlier | {kept['file_count']} "
                f"| {format_size(kept['total_size'])} | - |"
            )
    st.markdown("\n".join(rows))

    st.markdown(
        f"**Thermal pairs** {counts.get('thermal_eo', 0)} EO / "
        f"{counts.get('thermal_ir', 0)} IR"
    )

    if warnings:
        st.markdown(
            "**Location** ⚠️ you chose to continue anyway:\n"
            + "\n".join(f"- {md(w['detail'])}" for w in warnings)
        )
    else:
        st.markdown("**Location** ✓ all folders from the same area")

    space = storage_text("solar", sizes)
    if space:
        st.markdown(f"**Disk space** {space}")


def blocked(problems, same_place, enough_space, sizes, storage_key):
    """Show why the report cannot start yet, and return True; else False."""

    if problems is None:
        return True

    if problems:
        show_problems(problems)
        return True

    if not same_place:
        st.error(
            "The folders may not be from the same inspection area. Tick "
            "'Continue anyway' to proceed."
        )
        return True

    if not enough_space:
        st.error("Not enough free disk space. Tick 'Continue anyway' to proceed.")
        return True

    if (
        any(sizes.values())
        and not st.session_state.get(storage_key)
        and not check_storage_again("solar", sizes)
    ):
        st.error(
            "Free disk space has run low. Click the button again to "
            "review the warning."
        )
        return True

    return False


# ==================================================
# FORM
# ==================================================

def details_buttons(retry, review_key, fk):
    """Cancel and Next, under the form."""
    st.divider()
    col1, col2 = st.columns(2)
    if retry:
        col1.button(
            "Cancel",
            key=f"solar_cancel_{fk}",
            use_container_width=True,
            on_click=close_retry,
        )
    elif col1.button("Cancel", key=f"solar_cancel_{fk}", use_container_width=True):
        # A new form next time; st.rerun() closes the dialog.
        st.session_state.solar_form_key += 1
        st.rerun()
    col2.button(
        "Next",
        key=f"solar_next_{fk}",
        use_container_width=True,
        type="primary",
        on_click=go_to_review,
        args=(review_key,),
    )


def solar_form(report=None):
    """The new-report form, or, given a Failed report, the form to retry it.

    For a retry the fields start with the report's information, and each
    dataset keeps its uploaded images unless the user replaces them.
    """

    retry = report is not None

    if retry:
        round_ = st.session_state.get("solar_retry_round", 0)
        fk = f"r{report['id']}_{round_}"
        try:
            uploaded = api_client.get_solar_files(report["id"])
        except ApiError as error:
            st.error(f"The uploaded images could not be listed: {error}")
            return
        replaced = st.session_state.setdefault(f"solar_replaced_{fk}", set())
    else:
        fk = st.session_state.setdefault("solar_form_key", 0)
        uploaded = None
        replaced = None

    # The form. Hidden, not left out, on the review step: see confirm.py.
    review_key = f"solar_review_{fk}"
    form_key = f"solar_form_{fk}"

    with st.container(key=form_key):
        st.write("### Inspection Images")

        st.markdown(UPLOADER_CSS, unsafe_allow_html=True)
        settings = form_settings()

        initial = report or {}

        # Before the folders: their captions name the drone's file types.
        drone_model = drone_model_select(
            "solar",
            key=f"solar_drone_{fk}",
            default=initial.get("drone_model"),
        )

        # The datasets that get new files, {dataset: uploads or None}, and where
        # each one's summary goes.
        datasets = {}
        slots = {}

        with st.container(key="solar_folders"):
            for dataset, label in settings["solar_datasets"].items():

                if dataset == "thermal_eo":
                    st.info(
                        "**Thermal mission:** EO and IR images must come in "
                        "pairs: one EO image for each IR image, taken at the same "
                        "moment with the same field of view (FOV)."
                    )

                if retry and uploaded[dataset]["file_count"] and dataset not in replaced:
                    uploaded_dataset(dataset, label, uploaded[dataset], replaced, fk)
                    continue

                datasets[dataset], slots[dataset] = folder_uploader(
                    dataset, label, fk, settings, drone_model
                )

                if retry and uploaded[dataset]["file_count"]:
                    st.button(
                        f"Keep the {uploaded[dataset]['file_count']} uploaded files",
                        key=f"keep_{dataset}_{fk}",
                        on_click=replaced.discard,
                        args=(dataset,),
                    )

        sizes = {
            dataset: sum(upload.size for upload in datasets.get(dataset) or [])
            for dataset in settings["solar_datasets"]
        }
        storage_key = f"solar_storage_{fk}"
        enough_space = storage_notice("solar", sizes, key=storage_key)

        st.write("### Inspection Information")

        col1, col2 = st.columns(2)

        with col1:
            report_name = st.text_input(
                "Report Name",
                value=initial.get("report_name", ""),
                key=f"solar_name_{fk}",
                help="Letters, digits, '_' and '-' only",
            )
            uav_id = st.text_input(
                "UAV ID",
                value=initial.get("uav_id", ""),
                key=f"solar_uav_{fk}",
            )

        with col2:
            inspection_site = st.text_input(
                "Inspection Site",
                value=initial.get("inspection_site", ""),
                key=f"solar_site_{fk}",
            )
            # The latest capture time of the newly chosen thermal images.
            thermal = [
                upload
                for dataset in ("thermal_eo", "thermal_ir")
                for upload in datasets.get(dataset) or []
            ]
            taken = capture_range(thermal, f"solar_gps_{fk}")
            filled = prefill_datetime(
                f"solar_dt_{fk}",
                taken and taken[1],
                initial=(
                    datetime.fromisoformat(initial["inspection_datetime"])
                    if retry else None
                ),
            )
            inspection_dt = st.datetime_input(
                "Inspection Date Time",
                key=f"solar_dt_{fk}",
                step=timedelta(minutes=1),
            )
            if filled:
                st.caption(
                    "Filled in from the thermal images (latest capture). "
                    "Change it if needed."
                )

        parameters = {
            "report_name": report_name.strip(),
            "drone_model": drone_model,
            "inspection_site": inspection_site.strip(),
            "uav_id": uav_id.strip(),
            "inspection_datetime": inspection_dt and inspection_dt.isoformat(),
        }

        # Ask the server about the form as it stands. Every dataset with a picker
        # is sent, empty or not; datasets of a retry that keep their files are
        # left out, and the server checks those itself.
        chosen = {dataset: manifest(uploads or []) for dataset, uploads in datasets.items()}
        positions = gps_locations(datasets, cache_key=f"solar_gps_{fk}")
        try:
            result = check_solar(
                parameters, chosen, report["id"] if retry else None, positions
            )
            problems, warnings = result["problems"], result["warnings"]
        except ApiError as error:
            check_failed(error)
            problems, warnings = None, []

        for dataset, slot in slots.items():
            if slot is not None:
                show_summary(slot, datasets[dataset], problems_for(problems or [], dataset))

        same_place = show_warnings(warnings, key=f"solar_location_{fk}")

    # Checked when Next is clicked and on every run of the review, so
    # nothing that changed since (a name taken, the disk filling) slips by.
    ready = reviewing(review_key) and not blocked(
        problems, same_place, enough_space, sizes, storage_key
    )

    started = review(
        review_key,
        ready,
        form_key,
        lambda: solar_summary(
            parameters, inspection_dt, datasets, uploaded, warnings,
            sizes, f"solar_gps_{fk}",
        ),
        "Regenerate Report" if retry else "Start Processing",
    )

    if not started:
        if not reviewing(review_key):
            details_buttons(retry, review_key, fk)
        return

    new_files = {dataset: uploads for dataset, uploads in datasets.items() if uploads}

    try:
        if retry:
            resend_report(report["id"], parameters, new_files, uploaded)
        else:
            send_report(parameters, new_files)
    except ApiError as error:
        failed_to_start(review_key, str(error))
        return

    if retry:
        close_retry()
    else:
        st.session_state.solar_form_key += 1

    st.rerun()


@st.dialog("New Solar Panel Inspection", width="large")
def new_solar_report_dialog():
    solar_form()
