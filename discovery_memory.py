"""Local, independently tagged issues can suggest a run. Only Metron can verify a new match."""
from collections import defaultdict
from contextlib import closing, nullcontext
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
import zipfile
import zlib

import app
import coverage_priority
import discovery_candidates as names
import filename_identity
import gcd_offline
import in_book
import late_discovery
import metron
import pause_control
import pipeline_config
import research
import research_runtime
import reverse_image
import year_hints
from provider_wait import ProviderDeferred

VERSION = 1
DERIVED = 'Discovery from verified local evidence.'
MAX_PAGE_BYTES = 256 * 1024 * 1024
MAX_SIZE_DELTA = 512 * 1024  # ComicInfo, ZIP metadata and small differences in packing.
MAX_PAIRS = 3


def key(title):
    return ' '.join(in_book.tokens(title))


def parse(path):
    parts = names._parts(path, True)
    if not parts:
        return None
    title, number, year, inferred = parts
    volume = names.VOLUME_TAIL.search(title)
    if volume:
        title = title[:volume.start()].strip(' -:,')
    dates = set(re.findall(r'\(((?:19|20)\d\d)\)', path.stem))
    for pattern in (year_hints.COVER_DATE, year_hints.YEAR_WITH_WORDS, year_hints.SQUARE):
        dates.update(pattern.findall(path.stem))
    if (len(dates)>1 or not key(title) or re.search(r'\b(?:reprint|variant|facsimile|printing)\b', path.name,re.I)):
        return None
    return key(title), number, year or next(iter(dates), ''), int(volume[1]) if volume else None


def anchor(row, detail):
    """Require a recorded automatic write, a matching Metron URL and the cached issue itself."""
    md = json.loads(row['metadata'])
    path = Path(row['path'])
    if (gcd_offline.legends_path(path) or not coverage_priority.language_eligible(row,md)
            or DERIVED in md.get('Notes','') or 'Automatic verified lookup: Metron.' not in md.get('Notes','')):
        return None
    parsed = parse(path)
    if not parsed:
        return None
    title, number, year, volume = parsed
    run = detail.get('series') or {}
    date = str(detail.get('cover_date') or '')[:4]
    if (type(detail.get('id')) is not int or detail['id'] <= 0
            or md.get('Web') != f"https://metron.cloud/issue/{detail['id']}/"
            or type(run.get('id')) is not int or run['id'] <= 0 or not run.get('year_began')
            or run.get('language') != 'en' or (run.get('series_type') or {}).get('name') not in ('Single Issue','Limited Series')
            or detail.get('reprints') or not key(run.get('name')) or key(md.get('Series')) != key(run['name'])
            or str(md.get('Year')) != date or (year and year != date) or (volume and volume != run.get('volume'))
            or any(research.issue_number(n) != number for n in (md.get('Number'),detail.get('number')))):
        return None
    return dict(path=str(path), size=row['size'], mtime=row['mtime'], number=number, year=date,
                series=run['name'], start=str(run['year_began']), volume=run.get('volume'),
                metron_series_id=run['id'], metron_issue_id=detail['id'],
                aliases={title, key(run['name']), *(key(n) for n in run.get('alt_names') or [] if isinstance(n,str))})


def unchanged(row):
    try:
        stat = Path(app.filesystem_path(row['path'])).stat()
        return (stat.st_size,stat.st_mtime_ns) == (row['size'],row['mtime'])
    except OSError:
        return False


def pages(row):
    """Hash every ordered image's uncompressed bytes. No CRC, filename or size can authorize reuse."""
    if not unchanged(row):
        return None
    digest = hashlib.sha256()
    total = 0
    with zipfile.ZipFile(app.filesystem_path(row['path'])) as archive:
        images = reverse_image.images(archive)
        if not 3 <= len(images) <= 200 or sum(i.file_size for i in images) > MAX_PAGE_BYTES:
            return None
        for image in images:
            research_runtime.research_checkpoint()
            data = reverse_image.read_image(archive, image)
            total += len(data)
            if not data or total > MAX_PAGE_BYTES:
                return None
            digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest() if unchanged(row) else None


class Memory:
    def __init__(self, db, library, *, index=None):
        self.index = index
        self.library = Path(library)
        self.years = {}
        self.aliases = defaultdict(list)
        self.by_number = defaultdict(list)
        self.count = 0
        scope, args = app.scope_filter(library)
        # Keep the reusable index compact. No archive reads or remote lookups during indexing.
        automatic = {(coverage_priority.path_key(p), s, m) for p,s,m in db.execute(
            "SELECT path,output_size,output_mtime FROM write_ledger WHERE writer='automatic'")}
        for raw in db.execute("SELECT path,metadata,size,mtime FROM comics WHERE status='tagged' AND " + scope, args):
            row = dict(raw)
            if (coverage_priority.path_key(row['path']), row['size'], row['mtime']) not in automatic:
                continue
            try:
                web = json.loads(row['metadata']).get('Web','')
                if not re.fullmatch(r'https://metron\.cloud/issue/[1-9]\d*/', web):
                    continue
                cache_key = 'metron:' + web.replace('cloud/issue/', 'cloud/api/issue/') + '?'
                hit = db.execute('SELECT value FROM cache WHERE key=?',(cache_key,)).fetchone()
                item = anchor(row,json.loads(hit[0])) if hit else None
            except (ValueError, AttributeError, TypeError):
                continue
            if not item:
                continue
            self.count += 1
            self.by_number[item['number']].append(item)
            for title in item['aliases']:
                if title:
                    self.aliases[title].append(item)

    def issue_year(self, item, number):
        """One GCD issue of this number in the learned run. Never copy an anchor's date."""
        from gcd_matching import Matcher
        lookup = (item['series'], item['start'], number)
        if lookup not in self.years:
            if self.index is not None:
                source = nullcontext(self.index)
            else:
                if not pipeline_config.source_enabled('GCD offline'):
                    return ''
                active = gcd_offline.current()
                if not active:
                    return ''
                uri = (gcd_offline.root()/active['index']).resolve().as_uri()+'?mode=ro'
                source = closing(sqlite3.connect(uri,uri=True))
            with source as db:
                db.row_factory = sqlite3.Row
                matcher = Matcher(db)
                runs = [sid for sid, run in matcher.gcd_series(item['series'], strip_volume=False).items()
                        if run['pub_type']=='magazine' and not matcher.is_book_series(run)
                        and str(run['year_began'])==item['start']]
                issues = [i for i in matcher.issues_of(runs,number) if i['num_key']==number]
                self.years[lookup] = str(issues[0]['year']) if len(issues)==1 and issues[0]['year'] else ''
        return self.years[lookup]

    def suggest(self,row,diagnostics=None):
        diag = diagnostics if diagnostics is not None else {}
        path = Path(row['path'])
        parsed = parse(path)
        if (not parsed or filename_identity.query_parts(row) != filename_identity.parse_name(path)
                or not metron.discovery_allowed(row,json.loads(row.get('metadata') or '{}'))):
            return None
        title, number, year, volume = parsed
        ranges = names.RANGE.findall(path.parent.name)
        start = '' if ranges else year_hints.folder_year(path)
        if len(ranges)>1 or (ranges and year and not ranges[0][0] <= year <= ranges[0][1]):
            return None
        def compatible(item):
            return (Path(item['path']) != path and (not volume or volume == item['volume'])
                    and (not start or start==item['start']))
        witnesses = [a for a in self.aliases.get(title, ()) if a['number']!=number and compatible(a)]
        # Distinct issue numbers, one verified series ID. Never learn from the target issue.
        runs = {a['metron_series_id'] for a in witnesses}
        if len(runs)>1:
            diag['reason'] = 'multiple_verified_runs'
            return None
        distinct = {a['number']:a for a in witnesses}
        if len(distinct)>=2 and not year:
            year = self.issue_year(witnesses[0], number)
            if year and ranges and not ranges[0][0] <= year <= ranges[0][1]:
                diag['reason'] = 'date_conflict'
                return None
            diag['year_source'] = 'GCD' if year else 'unresolved'
        alias = list(distinct.values())[:2] if len(distinct)>=2 and year else []
        possible = [a for a in self.by_number.get(number, ()) if compatible(a) and title in a['aliases']
                    and (not year or year==a['year']) and abs(row['size']-a['size'])<=MAX_SIZE_DELTA
                    and (not ranges or ranges[0][0] <= a['year'] <= ranges[0][1])]
        if (len(possible)>MAX_PAIRS or len({a['metron_issue_id'] for a in possible})>1
                or any(runs and a['metron_series_id'] not in runs for a in possible)):
            diag['reason'] = 'ambiguous_duplicate'
            return None
        if not alias and not possible:
            return None
        clues = alias + possible
        digest = hashlib.sha256(json.dumps(sorted((a['path'],a['mtime'],a['size'],a['metron_issue_id'],
                                                   a['metron_series_id']) for a in clues)).encode()).hexdigest()
        subtitle = ''
        if names.SUBTITLE.fullmatch(path.stem):
            plain = re.sub(r'\([^()]*\)|\[[^]]*\]', '', path.stem)
            subtitle = re.sub(r'^.+?[ _-]+#?\d{1,3}\s*[-:]\s*','',plain).strip()
        return dict(alias=alias, possible=possible, number=number, year=year, subtitle=subtitle,
                    fingerprint=digest, library=self.library)


def confirm(row, evidence, *, duplicates=True):
    """Make a search hint, never a field set. A duplicate additionally pins the remote issue ID."""
    root = evidence['library'].resolve(strict=True)
    for candidate in [row, *evidence['alias'], *evidence['possible']]:
        if root not in Path(candidate['path']).resolve(strict=True).parents:
            return None
    if not unchanged(row):
        return None
    match = None
    if duplicates and evidence['possible']:
        target = pages(row)
        if target:
            match = next((a for a in evidence['possible'] if pages(a) == target), None)
        if not match:
            return None  # A failed content check cannot fall through to the alias route.
    if not match and (not evidence['alias'] or not all(unchanged(a) for a in evidence['alias'])):
        return None
    item = match or evidence['alias'][0]
    return dict(series=item['series'],number=evidence['number'],year=evidence['year'] or item['year'],subtitle=evidence['subtitle'],
                volume=item['volume'],start=item['start'],metron_series_id=item['metron_series_id'],
                metron_issue_id=item['metron_issue_id'] if match else None, format='issue',identifiers={},
                source='Verified local evidence',url=f"https://metron.cloud/series/{item['metron_series_id']}/",
                rule='duplicate_pages' if match else 'verified_alias')


_index = None
_lock = threading.Lock()


def catalog(history):
    global _index
    root = app.live_root()
    if not root:
        return None
    with _lock:
        version = str(app.DATA),root,gcd_offline.rules_stamp(),pipeline_config.source_enabled('GCD offline')
        # Batch bursts of new writes. A changed index or library takes effect immediately.
        now = time.monotonic()
        if (_index is None or _index[0] != version or (history != _index[1] and now - _index[2] > 120)
                or now - _index[2] > 1800):
            with app.db() as db:
                _index = version,history,now,Memory(db,root)
        return _index[3] if history == _index[1] else None


def printed_hold(row,previous):
    """Leave printed identities to the route that verifies their identifiers and publisher."""
    record = previous.get('late_discovery') or {}
    if record.get('signature') != [row['size'],row['mtime']]:
        return False
    clues = record.get('clues') or {}
    return bool(clues.get('conflicts') or record.get('review') or
                any(clues.get(k) for k in ('series','number','year','volume','isbn','ean','upc','publisher'))
                or any(v in ('ambiguous','conflict') for v in record.get('sources',{}).values()))


def pending(row, previous, schedule, mode, now):
    try:
        return _pending(row, previous, schedule, mode, now)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def _pending(row, previous, schedule, mode, now):
    if not mode or printed_hold(row,previous) or not late_discovery.eligible(row,json.loads(row.get('metadata') or '{}'),previous,schedule):
        return None
    memory = catalog(row.get('_history'))
    hint = memory.suggest(row) if memory else None
    if not hint:
        return None
    last = previous.get('discovery_memory') or {}
    stamp = [VERSION,mode,hint['fingerprint'],row['size'],row['mtime'],metron.rules_stamp(True),
             gcd_offline.rules_stamp(),sorted(pipeline_config.disabled_sources()),hint['year']]
    if last.get('stamp') == stamp and not 0 < last.get('next_at',0) <= now:
        return None
    return hint, stamp


def run(row, pending_evidence, mode):
    evidence, stamp = pending_evidence
    record = dict(stamp=stamp)
    try:
        research_runtime.research_checkpoint()
        hint = confirm(row,evidence)
        if not hint:
            return None, dict(record,outcome='page_or_anchor_mismatch')
        original = metron.discovery_hint(row,{}) or {}
        if original and (original.get('conflict') or original['year'] != hint['year']
                         or original['start'] != hint['start'] or key(original['series']) != key(hint['series'])):
            return None, dict(record,outcome='conflict')
        record.update(rule=hint['rule'],series_id=hint['metron_series_id'])
        if mode != 'write' or pipeline_config.memory_mode() != mode:
            return None, dict(record,outcome='review_only')
        if not metron.token():
            return None,dict(record,outcome='no_token',next_at=time.time()+86400)
        review = {}
        result = metron.lookup(row,{},followup=hint,review=review)
        if review:
            return None,dict(record,outcome='review_only',cover_review=review)
        if not result or not (result.get('cover_match') or {}).get('comparison'):
            return None, dict(record,outcome='no_verified_match')
        if pipeline_config.memory_mode() != mode:
            return None, dict(record,outcome='disabled')
        with app.db() as db:
            if (db.execute('SELECT MAX(id) FROM history').fetchone()[0] or 0) != (row.get('_history') or 0):
                return None,dict(record,outcome='history_changed',next_at=time.time()+120)
        return result,dict(record,outcome='verified')
    except pause_control.PauseRequested:
        raise
    except ProviderDeferred as exc:
        return None,dict(record,outcome='provider_wait',next_at=max(time.time()+3600,exc.retry_at))
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, zipfile.BadZipFile, EOFError, zlib.error) as exc:
        return None,dict(record,outcome=type(exc).__name__,next_at=time.time()+86400)
