"""Where an uploaded image was taken, read from its EXIF GPS tags.

Used for a retried Solar report: the datasets it keeps are on the server, so
the client cannot read their positions. frontend/components/gps.py reads the
newly chosen images the same way; tests/test_gps.py checks they agree.
"""

from functools import lru_cache

from PIL import Image

GPS_IFD = 0x8825
LAT_REF, LAT, LON_REF, LON = 1, 2, 3, 4


def _degrees(dms, ref):
    degrees, minutes, seconds = (float(x) for x in dms)
    value = degrees + minutes / 60 + seconds / 3600
    return -value if ref in ("S", "W") else value


def position(source):
    """(latitude, longitude) of an image file or file object, or None."""
    try:
        with Image.open(source) as image:
            gps = image.getexif().get_ifd(GPS_IFD)
        lat = _degrees(gps[LAT], gps.get(LAT_REF))
        lon = _degrees(gps[LON], gps.get(LON_REF))
    except Exception:
        return None

    # No fix: some cameras write 0, 0.
    if (lat, lon) == (0.0, 0.0) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return (round(lat, 7), round(lon, 7))


@lru_cache(maxsize=20_000)
def _cached(path, mtime_ns, size):
    return position(path)


def file_position(path):
    """Like position(), cached until the file changes. The check asks often."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return _cached(str(path), stat.st_mtime_ns, stat.st_size)
