"""Read-only sample of printed-clue and late-source discovery. No archive writes or queue."""
import argparse
from collections import Counter
from contextlib import closing, ExitStack
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import time
import urllib.parse
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[1]


def readonly(path):
    wal = path.with_name(path.name + '-wal')
    if wal.exists() and wal.stat().st_size:
        raise SystemExit('Pending database changes. Use a closed, checkpointed catalog.')
    con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
    con.row_factory = sqlite3.Row
    con.execute('pragma temp_store=memory')
    con.execute('pragma query_only=1')
    return con


def sample(db, library, limit, contains):
    import late_discovery, discovery_sources, filename_identity
    from gcd_index import series_key
    groups = [[], [], []]
    sql = """SELECT c.*, d.value FROM comics c JOIN discovery_records d USING(path)
             WHERE c.status='missing' AND json_extract(d.value,'$.outcome')='needs_identity_lookup'
             ORDER BY c.path"""
    for raw in db.execute(sql):
        row = dict(raw)
        path = Path(row['path'])
        if library not in path.parents or contains.casefold() not in str(path).casefold():
            continue
        prev = json.loads(row.pop('value'))
        if prev.get('signature') != [row['size'], row['mtime']]:
            continue
        if not late_discovery.eligible(row, json.loads(row['metadata'] or '{}'), prev, prev.get('source_schedule',{})):
            continue
        volume = filename_identity.collection(path)
        if volume and not volume[2] and series_key(volume[0]) in discovery_sources._MANGA_TITLES:
            group = 0
        else:
            group = 1 if re.search(r'\b(?:tpb|hc|volume|vol|v\d+|book)\b',path.name,re.I) else 2
        groups[group].append(row)
    rng = random.Random(1214)
    for group in groups:
        rng.shuffle(group)
    choices = []
    while any(groups) and len(choices) < limit:
        for group in groups:
            if group and len(choices) < limit:
                choices.append(group.pop())
    return choices


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', type=Path, default=Path(os.environ['LOCALAPPDATA'])/'ComicsMeta')
    parser.add_argument('--out', type=Path, required=True, help='New folder in project task scratch')
    parser.add_argument('--limit', type=int, default=40)
    parser.add_argument('--contains', default='', help='Local path substring, never sent to providers')
    parser.add_argument('--online', action='store_true', help='Allow bounded public lookups and Metron cover checks')
    parser.add_argument('--model', action='store_true', help='Explicitly use local Ollama while the installed app is paused')
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 500:
        parser.error('limit must be between 1 and 500')
    live, out = args.live.resolve(), args.out.resolve()
    config = json.loads((live/'config.json').read_text(encoding='utf-8'))
    automatic = config['automatic']
    library = Path(automatic.get('library_root') or automatic['root']).resolve(strict=True)
    if ((CODE/'.codex'/'scratch').resolve() not in out.parents or out.exists()
            or any(out == p or p in out.parents for p in (library,live))):
        parser.error('use a new project scratch folder outside the live state and library')
    out.mkdir(parents=True)
    state = out/'state'
    os.environ['COMICS_META_STATE_ROOT'] = str(state)
    sys.path.insert(0,str(CODE))
    import app, credential_store, late_discovery, metron, pipeline_config
    if app.STATE_ROOT != state:
        raise SystemExit('State isolation failed')
    data = live/'data'
    with ExitStack() as stack:
        db = stack.enter_context(closing(readonly(data/'catalog.sqlite')))
        if args.model and not db.execute('SELECT paused FROM processing_control WHERE id=1').fetchone()[0]:
            raise SystemExit('Reserve the local model by pausing the installed app before using --model.')
        gcd = data/'gcd-offline'
        index = None
        if (gcd/'current.json').is_file():
            name = json.loads((gcd/'current.json').read_text(encoding='utf-8'))['index']
            if not re.fullmatch('index-[0-9a-f]{32}\\.sqlite',name):
                raise SystemExit('Unrecognized local GCD index')
            index = stack.enter_context(closing(readonly(gcd/name)))
        stack.enter_context(patch.object(pipeline_config, 'load', return_value=config))
        rows = sample(db, library, args.limit, args.contains)
        if args.online:
            # Resolve the user's normal read-only credential chain in memory.
            # No credential or live config is copied into the preview state.
            with patch.object(app, 'STATE_ROOT', live):
                token = credential_store.setting('METRON_API_TOKEN', config=config)
            stack.enter_context(patch.object(metron,'token',return_value=token))
        else:
            stack.enter_context(patch.object(metron,'token',return_value='offline'))
        original = metron.request
        calls = []
        class Unavailable(Exception):
            pass
        def limited(endpoint, **params):
            key = 'metron:https://metron.cloud/api/' + endpoint + '?' + urllib.parse.urlencode(params)
            cached = db.execute('SELECT value FROM cache WHERE key=? AND fetched>?',(key,time.time()-7*86400)).fetchone()
            if cached:
                return json.loads(cached[0])
            if not args.online or len(calls) >= 10:
                raise Unavailable('offline_cache_miss' if not args.online else 'request_limit')
            for status in (data/'metron-status.json', state/'data'/'metron-status.json'):
                if not status.is_file():
                    continue
                current = json.loads(status.read_text(encoding='utf-8'))
                if (current.get('retry_at',0)>time.time() or current.get('sustained',{}).get('remaining',0)<=1000
                        or current.get('burst',{}).get('remaining',0)<=10):
                    raise Unavailable('provider_wait')
            if calls:
                time.sleep(max(0, calls[-1]+8-time.monotonic()))
            calls.append(time.monotonic())
            return original(endpoint, **params)
        stack.enter_context(patch.object(metron,'request',side_effect=limited))
        if not args.online:
            stack.enter_context(patch.object(metron,'verified_cover',side_effect=Unavailable('cover_not_checked')))
        totals = Counter()
        options = dict(mode='preview', online=args.online, use_model=args.model)
        output = stack.enter_context((out/'checked.jsonl').open('x',encoding='utf-8'))
        for row in rows:
            path = Path(row['path'])
            diag, review = {}, {}
            record = dict(path=str(path), sources=diag, review=review)
            try:
                if library not in path.resolve(strict=True).parents:
                    raise ValueError('archive outside library')
                evidence = data/'research'/('evidence-'+hashlib.sha256(str(path).encode()).hexdigest()+'.json')
                saved = json.loads(evidence.read_text(encoding='utf-8')) if evidence.is_file() else {}
                result, clues = late_discovery.inspect(row, saved, options, index=index, catalog_db=db,
                                                       publishers=False, cached_only=not args.online,
                                                       diagnostics=diag, review=review)
                record['clues'] = clues
                if result:
                    record['review']['Metron'] = dict(url=result['fields']['Web'], cover=result['cover_match'])
            except Unavailable as exc:
                diag['Metron'] = str(exc)
            except Exception as exc:
                diag['Preview'] = type(exc).__name__
            for provider in ('Printed clues','GCD offline','Open Library ISBN','MangaBaka','Metron'):
                diag.setdefault(provider,'not_asked')
            totals.update(f'{key}: {value}' for key,value in diag.items())
            output.write(json.dumps(record,ensure_ascii=False)+'\n')
            output.flush()
        summary = dict(checked=len(rows), online=args.online, model=args.model, metron_requests=len(calls),
                       run_checks_available=index is not None and pipeline_config.source_enabled('GCD offline'),
                       scope='Review only. No write plan. Neighbor and duplicate checks require local GCD and enabled matching rules.',
                       outcomes=totals)
        (out/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
        print(json.dumps(summary))


if __name__ == '__main__':
    main()
