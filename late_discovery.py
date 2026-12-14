"""Printed clues and extra catalogs, after the existing sources have missed."""
from pathlib import Path
import json
import re
import time

import app
import discovery_candidates
import filename_identity
import gcd_offline
import in_book
import metron
import pause_control
import pipeline_config
import research
import research_runtime
import source_scheduling
import year_hints
from provider_wait import ProviderDeferred

VERSION = 1
PRIMARY = ('Metron', 'GCD offline', 'ComicVine search', 'VerseDB')
IDENTIFIERS = ('isbn', 'upc', 'ean')
MAX_PER_PASS = 2


def stamp(options):
    return [VERSION, dict(options), metron.rules_stamp(True), gcd_offline.rules_stamp(),
            sorted(pipeline_config.disabled_sources())]


def eligible(row, old, previous, schedule):
    return (metron.discovery_allowed(row, old) and Path(row['path']).suffix.lower() == '.cbz'
            and not previous.get('hold') and not previous.get('dead_link')
            and not in_book.identity_blocked(old, previous)
            and pipeline_config.source_enabled('Metron')
            and all(schedule.get(name, {}).get('result') == 'no_verified_match'
                    for name in PRIMARY if pipeline_config.source_enabled(name)))


def due(row, previous, schedule, options, now):
    if not options or not eligible(row, json.loads(row.get('metadata') or '{}'), previous, schedule):
        return False
    last = previous.get('late_discovery') or {}
    return (last.get('stamp') != stamp(options) or last.get('signature') != [row['size'], row['mtime']]
            or 0 < last.get('next_at', 0) <= now)


def _publisher(value):
    from gcd_matching import canon_publisher
    return re.sub(r'comics?$', '', research.normalize(canon_publisher(value)))


def _same_title(left, right):
    return bool(in_book.tokens(left)) and in_book.tokens(left) == in_book.tokens(right)


def query(row, clues, candidates):
    """Combine compatible hints only. Neither the model nor a URL can select an edition alone."""
    if len(candidates) > 1 or clues.get('conflicts'):
        return None
    source = candidates[0] if candidates else {}
    path = Path(row['path'])
    series, number, year = filename_identity.query_parts(row)
    if (series, number, year) != filename_identity.parse_name(path):
        return None  # A deliberate catalog override takes precedence.
    year = year or year_hints.filename_year(path)
    volume = ''
    subtitle = ''
    label = metron.collection_identity(row, series, number)
    if label:
        series, number, subtitle = label
    else:
        parsed = discovery_candidates._parts(path, True)
        if parsed and parsed[3]:
            series, number = parsed[:2]
            if discovery_candidates.SUBTITLE.fullmatch(path.stem):
                subtitle = re.sub(r'\([^()]*\)|\[[^]]*\]', '', path.stem)
                subtitle = re.sub(r'^.+?[ _-]+#?\d{1,3}\s*[-:]\s*', '', subtitle).strip()
        tail = metron.VOLUME_TAIL.search(series)
        if tail:
            volume, series = str(int(tail[1])), series[:tail.start()].strip(' -:,')
    ids = {key: clues[key] for key in IDENTIFIERS if clues.get(key)}
    if not source and (ids or not any(clues.get(k) for k in ('series','number','year','volume'))):
        return None
    fmt = source.get('format', 'issue')
    if fmt not in ('book', 'issue') or (fmt == 'book' and not ids.get('isbn')):
        return None
    if fmt == 'issue' and (label or metron.binding_hint(path) or ids.get('isbn')):
        return None
    if source and not any(ids.get(key) and ids[key] == source.get(key) for key in IDENTIFIERS):
        return None
    proposed = dict(series=series, number=number, year=year, volume=volume)
    for hint in (clues, source):
        for field in ('series', 'number', 'year', 'volume', 'publisher'):
            value = str(hint.get(field) or '').strip()
            if not value:
                continue
            if field == 'volume' and label and hint is clues:
                if research.issue_number(value) != number:
                    return None
                continue  # Volume of this collection, not the publisher's run number.
            known = proposed.get(field)
            if known:
                if field == 'series':
                    if not _same_title(value, known):
                        return None
                elif field == 'publisher':
                    if _publisher(value) != _publisher(known):
                        return None
                elif research.issue_number(value) != research.issue_number(known):
                    return None
            proposed[field] = value
    if (not research.series_key(proposed['series']) or not re.fullmatch(r'\d{1,4}(?:\.\d{1,2})?', proposed['number'])
            or not re.fullmatch(r'(?:18|19|20)\d{2}', proposed['year'])):
        return None
    began = str(source.get('start') or '')
    ranges = discovery_candidates.RANGE.findall(path.parent.name)
    if ranges and (len(ranges) != 1 or not ranges[0][0] <= proposed['year'] <= ranges[0][1]):
        return None
    folder = '' if ranges else year_hints.folder_year(path)
    if began and folder and began != folder:
        return None
    proposed['volume'] = proposed.get('volume') or None
    return dict(proposed, start=began or folder, format=fmt, identifiers=ids, subtitle=subtitle,
                rule='printed_identifier' if ids else 'printed_issue', binding=metron.binding_hint(path),
                source=source.get('source', 'Printed issue'), url=source.get('url', ''))


def detail_agrees(hint, detail):
    """Verify printed identifiers and publisher using Metron, independent of filename and model."""
    series = detail.get('series') or {}
    if str(series.get('language') or '').casefold() not in ('en','eng','english'):
        return False
    if not metron.subtitle_agrees(hint.get('subtitle'), detail.get('title')):
        return False
    if hint.get('publisher') and _publisher(hint['publisher']) != _publisher((detail.get('publisher') or {}).get('name') or ''):
        return False
    if hint['format'] == 'book':
        kind = (series.get('series_type') or {}).get('name')
        if kind not in metron.COLLECTION_TYPES or (hint['binding'] and hint['binding'] != kind):
            return False
    for key, value in hint['identifiers'].items():
        actual = re.sub(r'[-\s]', '', str(detail.get('isbn' if key == 'isbn' else 'upc') or ''))
        if actual != value and not (key != 'isbn' and len(actual)==len(value)+5 and actual.startswith(value)):
            return False
    return True


def publisher_preview(row, hint, diagnostics):
    """The numbered-issue publisher verifier checks an actual product cover. Never plan its echoed fields."""
    import publisher_catalogs, providers
    if hint['format'] != 'issue' or providers.is_book(row, {}) or not hint.get('publisher'):
        return
    pub = _publisher(hint['publisher'])
    for code, label in publisher_catalogs.NAMES.items():
        if pub != _publisher(label) or not pipeline_config.source_enabled(label):
            continue
        old = dict(Series=hint['series'], Number=hint['number'], Year=hint['year'],
                   Publisher='Dark Horse Comics' if code == 'darkhorse_catalog' else label)
        result = publisher_catalogs.lookup(row, old, code)
        diagnostics[label] = 'verified_cover' if result else 'none'
        return


def inspect(row, saved, options, *, previous=None, index=None, publishers=True, diagnostics=None, review=None,
            cached_only=False, catalog_db=None):
    """Return evidence separately from a possible verified result. Never enqueue or edit an archive."""
    import printed_clues, discovery_sources
    diagnostics = diagnostics if diagnostics is not None else {}
    review = review if review is not None else {}
    signature = [row['size'], row['mtime']]
    path = Path(row['path'])
    stat = Path(app.filesystem_path(path)).stat()
    if [stat.st_size, stat.st_mtime_ns] != signature:
        return None, {'outcome':'changed'}
    research_runtime.research_checkpoint()
    cache = (previous or {}).get('late_discovery') or {}
    clues = cache.get('clues') if cache.get('signature') == signature and cache.get('reader') == [VERSION, options['use_model']] else None
    if not clues or clues.get('outcome') == 'unreadable' or (options['use_model'] and not clues.get('model_read')):
        clues = printed_clues.read(path, use_model=options['use_model'], unload=catalog_db is not None,
                                   saved=saved if saved.get('credits_signature') == signature else None)
    diagnostics['Printed clues'] = clues['outcome']
    if clues.get('conflicts') or clues['outcome'] == 'unreadable':
        if clues.get('conflicts'):
            review['reason'] = 'conflicting printed clues'
        return None, clues
    research_runtime.research_checkpoint()
    online = options['online'] and options['mode'] == 'preview'
    candidates = discovery_sources.candidates(row, clues, diagnostics=diagnostics, index=index, online=online)
    if any(value in ('ambiguous','conflict','error','throttled') for value in diagnostics.values()):
        if any(value in ('ambiguous','conflict') for value in diagnostics.values()):
            review['reason'] = 'conflicting or ambiguous catalog evidence'
        return None, clues
    hint = query(row, clues, candidates)
    if online:
        manga = discovery_sources.manga_match(row, clues, diagnostics=diagnostics, online=True)
        if manga:
            review['MangaBaka'] = manga
    if not hint:
        diagnostics['Metron'] = 'incomplete_or_conflicting'
        if candidates or any(clues.get(field) for field in ('series', 'number', 'year', 'volume')):
            review['reason'] = 'file and printed clues incomplete or conflicting'
        return None, clues
    review['query'] = {field:hint[field] for field in ('source','url','series','number','year','format')}
    normal = metron.discovery_hint(row, {}, index=index, catalog_db=catalog_db) or {}
    if normal.get('conflict') or (normal and (not _same_title(normal['series'],hint['series'])
            or normal['year'] != hint['year'] or normal['number'] != research.issue_number(hint['number'])
            or (hint['start'] and normal['start'] != hint['start'])
            or (hint['volume'] and normal.get('volume') and str(hint['volume']) != str(normal['volume'])))):
        diagnostics['Metron'] = 'conflict'
        review['reason'] = 'conflicting run or duplicate issue'
        return None, clues
    if normal:
        hint['start'] = normal['start']
        hint['volume'] = normal.get('volume') or hint['volume']
    research_runtime.research_checkpoint()
    if online and publishers:
        publisher_preview(row, hint, diagnostics)
    if options['mode'] == 'preview' and not online and not cached_only:
        diagnostics['Metron'] = 'offline'
        return None, clues
    if not metron.token():
        diagnostics['Metron'] = 'unavailable'
        return None, clues
    result = metron.lookup(row, {}, followup=hint)
    if result and not (result.get('cover_match') or {}).get('comparison'):
        result = None
    diagnostics['Metron'] = 'verified_cover' if result else 'no_verified_match'
    return result, clues


def run(row, previous, saved, options):
    """One bounded attempt. Cache only the reader output, never a reusable verification."""
    now = time.time()
    record = dict(stamp=stamp(options), signature=[row['size'], row['mtime']],
                  reader=[VERSION, options['use_model']], sources={}, review={})
    try:
        result, clues = inspect(row, saved, options, previous=previous, diagnostics=record['sources'], review=record['review'])
        record['clues'] = clues
        if result:
            record.update(issue_id=result['discovery']['issue_id'], cover=result['cover_match'])
        if (clues['outcome'] in ('changed','unreadable') or
                any(v in ('unavailable','throttled','error') for v in record['sources'].values())):
            record['next_at'] = now + 86400
        elif options['use_model'] and not clues.get('model_read'):
            record['next_at'] = now + 86400
        elif 'no_verified_match' in record['sources'].values():
            record['next_at'] = now + 30 * 86400
        return (result if options['mode'] == 'write' and pipeline_config.late_discovery() == options else None), record
    except pause_control.PauseRequested:
        raise
    except ProviderDeferred as exc:
        record.update(error='provider_wait', next_at=max(now+3600, exc.retry_at))
    except Exception as exc:
        record.update(error=type(exc).__name__, next_at=now+86400)
    return None, record
