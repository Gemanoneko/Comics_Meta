"""Additional search hints for Metron. A hint is never verified metadata."""
import json
import re
import sqlite3
from contextlib import closing, nullcontext
from pathlib import Path

import app
import filename_identity
import gcd_offline
import year_hints
from gcd_index import issue_number, series_key
from gcd_matching import BOOK_MARK, Matcher, VOLUME_TAIL


PAREN_NUMBER = re.compile(r'(.+?)\s*\(\s*#?(\d{1,3})\s*\)(?:\s*\([^()]*\))*\s*')
SUBTITLE = re.compile(r'(.+?)[ _-]+#?(\d{1,3})\s*[-:]\s*[A-Za-z].*')
RANGE = re.compile(r'[\[(]((?:19|20)\d\d)\s*[-–]\s*((?:19|20)\d\d)[\])]')
SKIP = re.compile(r'\b(?:chapter|annual|part|tome)\b|\bbook\s+(?:\d+|[ivxlc]+)\b|fan[ -]?made|complete\s+vol', re.I)
MAX_NEIGHBORS = 1000


class _Conflict(ValueError):
    """Contradictory evidence also blocks the yearless fallback."""


def _parts(path, filenames):
    name = path.stem
    if BOOK_MARK.search(name) or SKIP.search(name) or filename_identity.collection(path):
        return None
    series, number, year = filename_identity.parse_name(path)
    inferred = False
    if filenames and not number:
        match = PAREN_NUMBER.fullmatch(name) or SUBTITLE.fullmatch(name)
        if match:
            series, number = match[1].strip(' -_'), issue_number(match[2])
            inferred = True
    if not series_key(series) or not re.fullmatch(r'[0-9]{1,3}', number):
        return None
    tail = VOLUME_TAIL.search(series)
    if tail and (len(tail[1]) > 3 or not series_key(series[:tail.start()])):
        return None
    return series, number, year, inferred


def _anchor_run(path, series, number, matcher, runs, filenames, neighbors, catalog_db=None):
    """Return a GCD series ID, None for no consensus, or refuse conflicting evidence."""
    prefix = str(path)[:-len(path.name)]
    if not prefix:
        return None
    # Use the catalog's unique path index, including when the folder contains SQL wildcards.
    upper = prefix[:-1] + chr(ord(prefix[-1]) + 1)
    catalog = (app.DATA / 'catalog.sqlite').resolve()
    if catalog_db is None and not catalog.is_file():
        return None
    connection = nullcontext(catalog_db) if catalog_db is not None else closing(sqlite3.connect(catalog.as_uri() + '?mode=ro', uri=True))
    with connection as db:
        siblings = db.execute(
            "SELECT path,status,metadata FROM comics WHERE path>=? AND path<? AND status!='absent' LIMIT ?",
            (prefix, upper, MAX_NEIGHBORS + 1)).fetchall()
    if len(siblings) > MAX_NEIGHBORS:
        raise _Conflict('Too many potential anchors to check completely')
    anchors = set()
    run = None
    for other, status, raw in siblings:
        sibling = Path(other)
        if sibling == path or sibling.parent != path.parent:
            continue
        parsed = _parts(sibling, filenames)
        if not parsed or series_key(parsed[0]) != series_key(series):
            continue
        if parsed[1] == number:
            raise _Conflict('Another file in this folder has the same series and number')
        if not neighbors or status != 'tagged':
            continue
        md = json.loads(raw or '{}')
        if not isinstance(md, dict) or not all(md.get(k) for k in ('Series', 'Number', 'Year')):
            continue
        n = issue_number(md['Number'])
        if n != parsed[1]:
            continue
        key = series_key(md['Series'])
        same = [sid for sid, s in runs.items() if key in (s['key'], s['sort_key'])]
        matches = [i for i in matcher.issues_of(same, n)
                   if i['num_key'] == n and str(i['year']) == str(md['Year'])]
        if len(matches) != 1:
            continue
        found = matches[0]['series_id']
        if run is not None and found != run:
            raise _Conflict('Neighboring issues belong to different runs')
        run = found
        anchors.add(n)
    return run if len(anchors) >= 2 else None


def _candidate(row, path, parts, index, neighbors, filenames, catalog_db=None):
    series, number, year, inferred = parts
    years = set(re.findall(r'\(((?:19|20)\d\d)\)', path.stem))
    for pattern in (year_hints.COVER_DATE, year_hints.YEAR_WITH_WORDS, year_hints.SQUARE):
        years.update(pattern.findall(path.stem))
    ranges = RANGE.findall(path.parent.name)
    if len(years) > 1 or len(ranges) > 1:
        raise _Conflict('Conflicting dates')
    year = year or next(iter(years), '')
    tail = VOLUME_TAIL.search(series)
    if not (neighbors or (filenames and (inferred or tail or ranges))):
        return None
    matcher = Matcher(index)
    runs = {sid: s for sid, s in matcher.gcd_series(series).items() if not matcher.is_book_series(s)}
    anchor = _anchor_run(path, series, number, matcher, runs, filenames, neighbors, catalog_db)
    if not runs:
        return None
    # A range constrains the issue date, never supplies it. A standalone folder
    # year is a run start. Don't let one clue override another.
    start = year_hints.folder_year(path) if not ranges else ''
    matches = []
    for issue in matcher.issues_of([anchor] if anchor else runs, number):
        run = runs[issue['series_id']]
        date = str(issue['year'] or '')
        if issue['num_key'] != number or (year and year != date):
            continue
        if ranges and not (ranges[0][0] <= date <= ranges[0][1]):
            continue
        if start and start != str(run['year_began']):
            continue
        matches.append(issue)
    if len(matches) > 1 or (anchor and not matches):
        raise _Conflict('No unique target in the indicated run')
    if not matches or (anchor is None and not (filenames and (inferred or tail or ranges))):
        return None
    issue = matches[0]
    run = runs[issue['series_id']]
    if not issue['year'] or not run['year_began'] or not run['name']:
        return None
    if gcd_offline.lookup(row, {}, index=index):
        return None  # Preserve the existing GCD route.
    return dict(series=run['name'], number=number, year=str(issue['year']),
                start=str(run['year_began']), series_id=run['id'],
                format='issue' if run['pub_type']=='magazine' and not BOOK_MARK.search(run['fmt'] or '') else '',
                volume=int(tail[1]) if tail else None,
                rule='neighbors' if anchor else 'filename',
                url=f"https://www.comics.org/issue/{issue['id']}/")


def candidate(row, old, *, neighbors=True, filenames=True, catalog_db=None, index=None):
    """Read only GCD and catalog siblings. Return a search hint, a conflict marker or None."""
    from coverage_priority import language_eligible
    if old or row.get('status', 'missing') != 'missing' or not (neighbors or filenames):
        return None
    path = Path(row['path'])
    if gcd_offline.legends_path(path) or not language_eligible(row, old):
        return None
    parts = _parts(path, filenames)
    if not parts or filename_identity.query_parts(row) != filename_identity.parse_name(path):
        return None  # Do not reinterpret catalog overrides.
    try:
        if index is not None:
            return _candidate(row, path, parts, index, neighbors, filenames, catalog_db)
        active = gcd_offline.current()
        if not active:
            return None
        uri = (gcd_offline.root() / active['index']).resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as index:
            index.row_factory = sqlite3.Row
            return _candidate(row, path, parts, index, neighbors, filenames)
    except _Conflict:
        return {'conflict': True}
    except (OSError, ValueError, sqlite3.Error):
        return None
