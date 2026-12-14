"""Exact printed identifiers and opt-in, bounded edition previews.

No local archive content is sent. Identifier results are *hints* for Metron's
independent issue/detail/cover check. MangaBaka is preview-only.
"""
from contextlib import closing, nullcontext
import http.client
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from PIL import Image

import cover_match
import coverage_priority
import filename_identity
import gcd_offline
from gcd_index import gtin, issue_number, series_key
from gcd_matching import Matcher, canon_publisher, BOOK_MARK
import pipeline_config
import printed_clues
import research_runtime

GCD = 'GCD offline'
ISBN = 'Open Library ISBN'
MANGA = 'MangaBaka'
AGENT = 'ComicsMetaOrganizer/0.6 (personal library; https://github.com/Gemanoneko/Comics_Meta)'
_ERRORS = (ValueError, TypeError, KeyError, AttributeError, OSError, http.client.HTTPException)
_lock = threading.Lock()
_next = {}
_cache = {}
_budget = {ISBN: 8, MANGA: 36}


class _Hold(Exception):
    pass


class _Redirect(urllib.request.HTTPRedirectHandler):
    """The ISBN endpoint redirects to a canonical Open Library edition."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if (re.fullmatch(r'https://openlibrary\.org/isbn/[0-9]{13}\.json', req.full_url)
                and re.fullmatch(r'https://openlibrary\.org/books/OL[0-9]+M\.json', newurl)):
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None


def _get(source, url, *, image=False):
    # URLs are constructed here from fixed origins and validated components.
    # No redirects to third parties, HTML scraping, or storage of cover bytes.
    research_runtime.research_checkpoint()
    with _lock:
        if url in _cache:
            return _cache[url]
        if time.monotonic() < _next.get(source, 0) or _budget[source] <= 0:
            raise _Hold()
        _budget[source] -= 1
        _next[source] = time.monotonic() + (60 if source == ISBN else 2.1)
    req = urllib.request.Request(url, headers={'User-Agent': AGENT,
                                  'Accept': 'image/*' if image else 'application/json'})
    limit = (10 if image else 2) * 1024 * 1024
    try:
        with urllib.request.build_opener(_Redirect()).open(req, timeout=10) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {}
        if exc.code == 429:
            with _lock:
                _budget[source] = 0
            raise _Hold() from exc
        raise
    if len(data) > limit:
        raise ValueError('Reference too large')
    if image:
        return data
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError('Invalid reference')
    with _lock:
        _cache[url] = result
    return result


def _eligible(row, clues):
    return (row.get('status') == 'missing' and not clues.get('conflicts')
            and not gcd_offline.legends_path(row['path'])
            and coverage_priority.language_eligible(row, {}))


def _identity(row):
    title, number, year = filename_identity.parse_name(row['path'])
    edition = filename_identity.collection(row['path'])
    if edition:
        return edition[0], edition[1], year, True
    return title, number, year, bool(BOOK_MARK.search(Path(row['path']).stem))


def _agree(row, clues, hint):
    title, number, year, book = _identity(row)
    if not series_key(title) or series_key(title) != series_key(hint['series']):
        return False
    if book and hint['format'] != 'book':
        return False
    if not book and number and hint['format'] != 'issue':
        return False
    pub = clues.get('publisher')
    if pub and series_key(canon_publisher(pub)) != series_key(canon_publisher(hint['publisher'])):
        return False
    return (all(not y or str(y) == hint['year'] for y in (year, clues.get('year')))
            and all(not n or issue_number(n) == hint['number'] for n in
                    (number, clues.get('number'), clues.get('volume') if book else None)))


def _connection(index):
    if index is not None:
        return nullcontext(index)
    current = gcd_offline.current()
    if not current:
        return nullcontext(None)
    uri = (gcd_offline.root() / current['index']).resolve().as_uri() + '?mode=ro'
    return closing(sqlite3.connect(uri, uri=True))


def _gcd(row, identifier, index):
    # The existing index has no ISBN index. Narrow by indexed title keys,
    # then demand one exact checksum-valid code in all those runs.
    title = _identity(row)[0]
    key = series_key(title)
    if not key:
        return None
    query = """SELECT i.id, i.num_txt, i.year, i.isbn, i.barcode, s.name, s.year_began,
                    s.publisher, s.pub_type, s.fmt
               FROM series s JOIN issue i ON s.id=i.series_id
               WHERE s.lang='en' AND (s.key=? OR s.sort_key=?) LIMIT 2501"""
    with _connection(index) as con:
        if con is None:
            return None
        rows = con.execute(query, (key, key)).fetchall()
    if len(rows) > 2500:
        raise _Hold()
    hits = []
    for iid, number, year, isbn, barcode, series, start, publisher, pub_type, fmt in rows:
        codes = {printed_clues.normalize_gtin(i) for i in (isbn or '', gtin(barcode))}
        if identifier not in codes:
            continue
        book = Matcher(None).is_book_series(dict(pub_type=pub_type, fmt=fmt))
        hits.append(dict(series=series, number=issue_number(number or ''), year=str(year or ''),
                         start=str(start or ''), volume='', source=GCD,
                         url=f'https://www.comics.org/issue/{iid}/', publisher=publisher or '',
                         format='book' if book else 'issue'))
    if len(hits) > 1:
        raise _Hold()
    return hits[0] if hits else None


def _book(isbn):
    data = _get(ISBN, f'https://openlibrary.org/isbn/{isbn}.json')
    if not data:
        return None
    codes = [*data.get('isbn_13', []), *data.get('isbn_10', [])]
    if {printed_clues.normalize_gtin(x) for x in codes} != {isbn}:
        return None
    key = data.get('key', '')
    years = re.findall(r'\b(?:19|20)[0-9]{2}\b', data.get('publish_date', ''))
    publishers = data.get('publishers', [])
    if len(years) != 1 or len(publishers) != 1 or not re.fullmatch('/books/OL[0-9]+M', key):
        return None
    title = data['title']
    subtitle = data.get('subtitle', '')
    words = 'one two three four five six seven eight nine ten'.split()
    edition = re.fullmatch(r'(.+?)[\s,:-]+(?:volume|vol\.?|book)\s+([0-9]{1,3}|[a-z]+)',
                           (title + ' ' + subtitle).strip(), re.I)
    if not edition:
        return None
    label = edition[2].lower()
    number = str(words.index(label) + 1) if label in words else issue_number(label)
    if not number.isdigit() or number == '0':
        return None
    return dict(series=edition[1].strip(), number=number, year=years[0], start='', volume='',
                source=ISBN, url='https://openlibrary.org'+key, publisher=publishers[0], format='book')


def candidates(row, clues, *, diagnostics=None, online=False, index=None):
    """One exact search hint at most. A contradictory identifier stops fallback."""
    diag = {} if diagnostics is None else diagnostics
    if not _eligible(row, clues):
        diag[GCD] = 'conflict' if clues.get('conflicts') else 'ineligible'
        return []
    codes = {k: clues[k] for k in ('isbn','upc','ean') if clues.get(k)}
    if not codes:
        diag[GCD] = 'none'
        return []
    if len(codes) != 1:
        diag[GCD] = 'conflict'
        return []
    field, raw = next(iter(codes.items()))
    if not isinstance(raw, str) or not re.fullmatch('[0-9]{12}' if field == 'upc' else '[0-9]{13}', raw):
        diag[GCD] = 'conflict'
        return []
    code = printed_clues.normalize_gtin(raw)
    if not code or code.startswith('9790') or (field == 'isbn') != code.startswith(('978','979')):
        diag[GCD] = 'conflict'
        return []
    for source in (GCD, ISBN):
        if source == ISBN and (not online or field != 'isbn'):
            diag[source] = 'offline' if not online else 'ineligible'
            continue
        if not pipeline_config.source_enabled(source):
            diag[source] = 'disabled'
            continue
        try:
            result = _gcd(row, code, index) if source == GCD else _book(code)
            if not result:
                diag[source] = 'none'
                continue
            if (not result['year'] or not result['number'] or not result['publisher']
                    or not _agree(row, clues, result)):
                diag[source] = 'conflict'
                return []
            diag[source] = 'candidate'
            return [dict(result, **codes)]
        except _Hold:
            diag[source] = 'ambiguous' if source == GCD else 'throttled'
            return []
        except (*_ERRORS, sqlite3.Error):
            diag[source] = 'error'
            return []
    return []

# Explicit public titles observed in the 2026-11-18 pilot. Never send a folder,
# scanner tags, file stem or model text to a remote search service.
_MANGA_TITLES = {series_key(x): x for x in (
    'The Drops of God', 'Blade of the Immortal', 'Lone Wolf and Cub', 'MPD-Psycho',
    'Banya', 'Akira', 'Eden', 'Old Boy', 'Berserk', 'Kurosagi', 'Mother Sarah',
    'Atom: The Beginning', 'Gannibal', 'Gantz', 'Shadow Lady', 'Appleseed',
    'Ghost in the Shell', 'Path of the Assassin', 'Samurai Executioner',
    'The Venus Wars', 'Gunsmith Cats', 'Vampire Hunter D', 'New Lone Wolf and Cub',
)}
_MANGA_TITLES['lonewolfcub'] = 'Lone Wolf and Cub'
ATTRIBUTION = ('MangaBaka, CC BY-NC-SA 4.0, https://mangabaka.org/about/data-license. '
               'Local volume match. Cover rights remain with their respective owners.')


def _manga_get(url, *, image=False):
    import pause_control
    with _lock:
        delay = 0 if url in _cache else _next.get(MANGA, 0) - time.monotonic()
    if delay > 0:
        pause_control.sleep(min(delay, 2.1))
    return _get(MANGA, url, image=image)


def _manga(row, clues, diag):
    edition = filename_identity.collection(row['path'])
    if not edition or edition[2] or re.search(r'\b(omnibus|deluxe|compendium|box set)\b',
                                              Path(row['path']).stem, re.I):
        diag[MANGA] = 'ineligible'
        return None
    title = _MANGA_TITLES.get(series_key(edition[0]))
    volume = edition[1]
    if not title:
        diag[MANGA] = 'ineligible'
        return None
    if (any(n and issue_number(n) != volume for n in (clues.get('volume'), clues.get('number')))
            or (clues.get('series') and series_key(clues['series']) != series_key(edition[0]))):
        diag[MANGA] = 'conflict'
        return None
    base = 'https://api.mangabaka.org/v1/series/'
    search = _manga_get(base + 'search?' + urllib.parse.urlencode({'q': title, 'limit': 50}))
    if search.get('pagination', {}).get('next'):
        diag[MANGA] = 'ambiguous'
        return None
    ids = [s['id'] for s in search.get('data', [])
           if s.get('type') in ('manga', 'manhwa', 'manhua', 'oel')
           and s.get('state') == 'active' and series_key(s['title']) == series_key(title)]
    if len(ids) != 1 or type(ids[0]) is not int:
        diag[MANGA] = 'ambiguous' if ids else 'none'
        return None
    ref = ids[0]
    listing = _manga_get(f'{base}{ref}/images?type=volume&language=en&limit=50')
    if listing.get('pagination', {}).get('next'):
        diag[MANGA] = 'ambiguous'
        return None
    images = [r for r in listing.get('data', []) if r.get('type') == 'volume' and r.get('language') == 'en'
              and r.get('series_id') == ref and r.get('index_numeric') == int(volume) and not r.get('note')]
    if len(images) != 1:
        diag[MANGA] = 'ambiguous' if images else 'none'
        return None
    url = images[0]['image']['raw']['url']
    if not re.fullmatch(r'https://images\.mangabaka\.dev/[a-f0-9/]+(?:\.jpg)?', url):
        diag[MANGA] = 'error'
        return None
    remote = _manga_get(url, image=True)
    comparison = cover_match.archive_match(row['path'], remote) if remote else None
    if not comparison:
        diag[MANGA] = 'cover_refused'
        return None
    diag[MANGA] = 'verified_cover'
    return dict(series=title, number=volume, source=MANGA, url=f'https://mangabaka.org/manga/{ref}',
                cover_match=comparison, attribution=ATTRIBUTION)


def manga_match(row, clues, *, diagnostics=None, online=False):
    """Preview an explicitly labelled manga volume. Never supply issue or publication fields."""
    diag = {} if diagnostics is None else diagnostics
    if not online or not pipeline_config.source_enabled(MANGA):
        diag[MANGA] = 'offline' if not online else 'disabled'
        return None
    if not _eligible(row, clues):
        diag[MANGA] = 'ineligible'
        return None
    try:
        return _manga(row, clues, diag)
    except _Hold:
        diag[MANGA] = 'throttled'
    except (*_ERRORS, zipfile.BadZipFile, Image.DecompressionBombError, EOFError, RuntimeError):
        diag[MANGA] = 'error'
    return None
