"""Where and when each chosen image was taken, read from its EXIF tags.

DJI M4T and M4TD write the position into every JPEG, the IR R-JPEGs too. The
form sends the positions with the check, and the server warns if the
folders were taken in different places (backend/upload_rules.py). The
capture times are shown in the summary before processing, and fill in the
Inspection Date Time (prefill.py).
backend/image_gps.py reads positions the same way; tests/test_gps.py checks
they agree.

read_video_created() does the same for the Right-of-Way MP4.
"""

import struct
from datetime import datetime, timedelta

import streamlit as st
from PIL import Image

GPS_IFD = 0x8825
EXIF_IFD = 0x8769
LAT_REF, LAT, LON_REF, LON = 1, 2, 3, 4
DATETIME_ORIGINAL = 36867
DATETIME = 306


def _degrees(dms, ref):
    degrees, minutes, seconds = (float(x) for x in dms)
    value = degrees + minutes / 60 + seconds / 3600
    return -value if ref in ("S", "W") else value


def _position(exif):
    try:
        gps = exif.get_ifd(GPS_IFD)
        lat = _degrees(gps[LAT], gps.get(LAT_REF))
        lon = _degrees(gps[LON], gps.get(LON_REF))
    except Exception:
        return None

    # No fix: some cameras write 0, 0.
    if (lat, lon) == (0.0, 0.0) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return (round(lat, 7), round(lon, 7))


def _taken(exif):
    try:
        text = exif.get_ifd(EXIF_IFD).get(DATETIME_ORIGINAL) or exif.get(DATETIME)
        return datetime.strptime(str(text).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except Exception:
        return None


def read_image_info(upload):
    """(position, taken) of an image: (lat, lon) or None, datetime or None.

    Reads only the image's header. upload is a Streamlit UploadedFile, or any
    file object; it is rewound afterwards.
    """
    try:
        upload.seek(0)
        with Image.open(upload) as image:
            exif = image.getexif()
        return _position(exif), _taken(exif)
    except Exception:
        return None, None
    finally:
        upload.seek(0)


def read_gps(upload):
    """(latitude, longitude) of an image, or None if it has no position."""
    return read_image_info(upload)[0]


def _infos(datasets, cache_key):
    """{file_id: (position, taken)}. Each file is read once per form."""
    known = st.session_state.setdefault(cache_key, {})
    new = [
        upload
        for uploads in datasets.values()
        for upload in uploads or []
        if upload.file_id not in known
    ]

    if new:
        with st.spinner(f"Reading the GPS positions of {len(new)} images..."):
            for upload in new:
                known[upload.file_id] = read_image_info(upload)

    return known


def locations(datasets, cache_key):
    """{dataset: [position or None]} of the chosen images.

    datasets: {dataset: uploads or None}.
    """
    known = _infos(datasets, cache_key)
    return {
        dataset: [known[upload.file_id][0] for upload in uploads]
        for dataset, uploads in datasets.items()
        if uploads
    }


def capture_range(uploads, cache_key):
    """(first, last) capture time of the images, or None if none has one."""
    known = _infos({"": uploads}, cache_key)
    times = [known[upload.file_id][1] for upload in uploads or []]
    times = [t for t in times if t is not None]
    return (min(times), max(times)) if times else None


# MP4 times count seconds from this moment.
MP4_EPOCH = datetime(1904, 1, 1)


def _boxes(file, start, end):
    """(type, body start, end) of each MP4 box between start and end."""
    pos = start
    while pos + 8 <= end:
        file.seek(pos)
        header = file.read(8)
        if len(header) < 8:
            return
        size, kind = struct.unpack(">I4s", header)
        body = pos + 8
        if size == 1:
            size = struct.unpack(">Q", file.read(8))[0]
            body += 8
        elif size == 0:
            size = end - pos
        if size < body - pos:
            return
        yield kind, body, pos + size
        pos += size


def read_video_created(upload):
    """When an MP4 was recorded, from its moov/mvhd header, or None.

    MP4s have no EXIF; this is their equivalent. Only box headers are read,
    whichever end of the file the moov box is at. The upload is rewound.
    The time is returned as written, with no timezone conversion.
    """
    try:
        upload.seek(0, 2)
        end = upload.tell()
        for kind, body, box_end in _boxes(upload, 0, end):
            if kind != b"moov":
                continue
            for inner, mvhd, _ in _boxes(upload, body, box_end):
                if inner != b"mvhd":
                    continue
                upload.seek(mvhd)
                version = upload.read(4)[0]
                if version == 1:
                    created = struct.unpack(">Q", upload.read(8))[0]
                else:
                    created = struct.unpack(">I", upload.read(4))[0]
                taken = MP4_EPOCH + timedelta(seconds=created)
                # 0, or a camera clock that was never set.
                return taken if taken.year >= 2000 else None
        return None
    except Exception:
        return None
    finally:
        upload.seek(0)


def video_created(upload, cache_key):
    """read_video_created(), read once per file per form."""
    known = st.session_state.setdefault(cache_key, {})
    if upload.file_id not in known:
        known[upload.file_id] = read_video_created(upload)
    return known[upload.file_id]
