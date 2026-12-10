"""Where and when each chosen image was taken, read from its EXIF tags.

DJI M4T and M4TD write the position into every JPEG, the IR R-JPEGs too. The
form sends the positions with the check, and the server warns if the
folders were taken in different places (backend/upload_rules.py). The
capture times are only shown, in the summary before processing.
backend/image_gps.py reads positions the same way; tests/test_gps.py checks
they agree.
"""

from datetime import datetime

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
