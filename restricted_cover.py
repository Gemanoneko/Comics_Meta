"""Secondary image evidence for an independently identified single issue.

Called only after a failed standard comparison. The CLI benchmark and the app
share the edition gate and the fixed December 14 pilot thresholds.
"""
import datetime
import io
import re
import threading
import zipfile

from PIL import Image

import reverse_image

NO_MATCH = (0, 0.0, 0)
# One decoded pair per process. Comparing more pairs must not multiply the
# memory used for decoding large scans in parallel lookahead workers.
_slot = threading.Lock()
_OTHER_EDITION = re.compile(
    r'\b(?:reprints?|facsimile|variant|omnibus|trade paperback|tpb|hardcover|'
    r'collection|collected edition|second printing|third printing|\d+(?:nd|rd|th) printing)\b',
    re.I,
)


def _title(text):
    return ''.join(c for c in text.casefold() if c.isalnum()) if isinstance(text, str) else ''


def _number(raw):
    text = str(raw)
    if not re.fullmatch(r'[0-9]{1,4}(?:\.[0-9]{1,2})?', text):
        return ''
    left, _, right = text.partition('.')
    return (str(int(left)) + '.' + right.rstrip('0')).rstrip('.')


def eligible(expected, detail):
    """Never derive the expected edition from the remote record being tested."""
    if not isinstance(expected, dict) or not isinstance(detail, dict) or expected.get('format') != 'issue':
        return False
    series = detail.get('series')
    if not isinstance(series, dict) or not isinstance(series.get('series_type'), dict):
        return False
    if (series['series_type'].get('name') not in ('Single Issue', 'Limited Series')
            or series.get('language') != 'en' or detail.get('variants') != []
            or detail.get('reprints') != []):
        return False
    for obj in (expected, detail, series):
        if any(obj.get(key) for key in ('variant', 'variants', 'reprint', 'reprints',
                                       'is_reprint', 'is_variant', 'conflict', 'conflicts')):
            return False
        for field in ('title', 'name', 'series' if obj is expected else 'edition'):
            if _OTHER_EDITION.search(str(obj.get(field) or '')):
                return False
    for obj in (detail, series):
        if type(obj.get('id')) is not int or obj['id'] <= 0:
            return False
    for field, found in (('series_id', series['id']), ('volume', series.get('volume')),
                         ('issue_id', detail['id'])):
        if expected.get(field) not in (None, '') and str(expected[field]) != str(found):
            return False
    date = detail.get('cover_date')
    if not isinstance(date, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', date):
        return False
    try:
        year = datetime.date.fromisoformat(date).year
    except ValueError:
        return False
    start = str(expected.get('start'))
    title, number = _title(expected.get('series')), _number(expected.get('number'))
    return (bool(title and number) and title == _title(series.get('name'))
            and number == _number(detail.get('number')) and str(year) == str(expected.get('year'))
            and bool(re.fullmatch('[0-9]{4}', start)) and 1800 <= int(start) <= year
            and start == str(series.get('year_began')))


def features(data):
    """Reject oversized or unsupported formats before asking OpenCV to decode."""
    if not isinstance(data, bytes) or not 0 < len(data) <= reverse_image.COVER_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data), formats=('JPEG', 'PNG', 'WEBP', 'BMP')) as image:
            if (max(image.size) > 12000 or image.width * image.height > 24_000_000
                    or getattr(image, 'is_animated', False)):
                return None
        import cv2 as cv
        import numpy as np
        grey = cv.imdecode(np.frombuffer(data, dtype=np.uint8), cv.IMREAD_GRAYSCALE)
        if grey is None:
            return None
        thumb = cv.resize(grey, (550, 800), interpolation=cv.INTER_AREA)
        points, descriptors = cv.ORB_create(nfeatures=1400).detectAndCompute(thumb, None)
        if descriptors is None or len(points) < 2:
            return None
        return np.float32([p.pt for p in points]), descriptors
    except Exception:
        # A missing native dependency, malformed image or failed decoder cannot
        # supply cover evidence. This optional path must fail closed.
        return None


def score(a, b):
    if a is None or b is None:
        return NO_MATCH
    import cv2 as cv
    import numpy as np
    links = [pair[0] for pair in cv.BFMatcher(cv.NORM_HAMMING).knnMatch(a[1], b[1], k=2)
             if len(pair) == 2 and pair[0].distance < .70 * pair[1].distance]
    if len(links) < 10:
        return NO_MATCH
    x = np.float32([a[0][link.queryIdx] for link in links])
    y = np.float32([b[0][link.trainIdx] for link in links])
    transform, mask = cv.estimateAffine2D(x, y, ransacReprojThreshold=4)
    if transform is None or mask is None or not (
            .75 < transform[0, 0] < 1.25 and .75 < transform[1, 1] < 1.25
            and abs(transform[0, 1]) < .1 and abs(transform[1, 0]) < .1):
        return NO_MATCH
    good = x[mask.ravel() == 1]
    cells = {(int(i // 138), int(j // 200)) for i, j in good}
    return len(good), round(len(good) / len(links), 3), len(cells)


def accepted(measurement):
    count, ratio, cells = measurement
    return count >= 200 and ratio >= .80 and cells >= 10


def compare(local, remote):
    with _slot:
        try:
            return accepted(score(features(local), features(remote)))
        except Exception:
            return False


def verify(path, remote_bytes, expected, detail, *, enabled=False):
    """Use only page one and the primary cover of this exact issue."""
    if enabled is not True or not eligible(expected, detail):
        return None
    try:
        local, _, _ = reverse_image.cover(path, 0)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, EOFError, RuntimeError):
        return None
    if compare(local, remote_bytes):
        return {'comparison': 'restricted_orb', 'page': 1}
    return None
