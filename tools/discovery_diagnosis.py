"""Explain every missing archive using local evidence only. Never enqueue a write."""
import argparse
from collections import Counter
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import re
import sys
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(CODE))
from tools.discovery_preview import readonly


def classify(row, previous, memory, db, index, remaining):
    import coverage_priority, discovery_memory, gcd_offline, late_discovery, metron
    old = json.loads(row['metadata'] or '{}')
    schedule = previous.get('source_schedule', {})
    info = dict(path=row['path'], outcome=previous.get('outcome', 'not_checked'),
                sources={name:attempt.get('result') for name,attempt in schedule.items() if name in late_discovery.PRIMARY})
    if previous.get('signature') == [row['size'],row['mtime']]:
        review = (schedule.get('Metron',{}).get('cover_review') or
                  (previous.get('discovery_memory') or {}).get('cover_review'))
        if review:
            info['cover_review'] = review
    def reason(value):
        return dict(info,reason=value)
    if previous.get('outcome')=='excluded_language' or not coverage_priority.language_eligible(row,old):
        return reason('excluded_language')
    if gcd_offline.legends_path(row['path']):
        return reason('held_legends')
    if old or previous.get('hold') or previous.get('conflict_issue') or previous.get('dead_link'):
        return reason('held_identity')
    if previous.get('signature') != [row['size'],row['mtime']]:
        return reason('new_or_changed')
    if previous.get('outcome') != 'needs_identity_lookup':
        return reason('other_recorded_outcome')
    if discovery_memory.printed_hold(row,previous):
        return reason('held_printed_evidence')
    if not late_discovery.eligible(row,old,previous,schedule):
        return reason('ordinary_sources_not_settled')
    diag = {}
    hint = memory.suggest(row,diag)
    if diag.get('reason'):
        return reason(diag['reason'])
    if not hint:
        parts = discovery_memory.parse(Path(row['path']))
        if not parts:
            return reason('no_supported_issue_number_or_format')
        if not parts[2]:
            return reason('no_unique_issue_year')
        return reason('insufficient_verified_anchors')
    if hint['possible']:
        if len(hint['possible']) > remaining[0]:
            return reason('duplicate_check_budget')
        remaining[0] -= len(hint['possible'])
    try:
        suggestion = discovery_memory.confirm(row,hint)
    except (OSError, ValueError, RuntimeError, EOFError, discovery_memory.zipfile.BadZipFile, discovery_memory.zlib.error):
        return reason('unreadable_evidence')
    if not suggestion:
        return reason('duplicate_pages_differ_or_unavailable' if hint['possible'] else 'anchor_changed_or_unavailable')
    ordinary = metron.discovery_hint(row,{},index=index,catalog_db=db) or {}
    if ordinary and (ordinary.get('conflict') or ordinary['year'] != suggestion['year']
                     or ordinary['start'] != suggestion['start']
                     or discovery_memory.key(ordinary['series']) != discovery_memory.key(suggestion['series'])):
        return reason('conflicting_run_or_duplicate')
    info['lead'] = {name:suggestion[name] for name in ('series','number','year','start','metron_series_id','metron_issue_id','url')}
    info['year_source'] = diag.get('year_source','verified_duplicate' if hint['possible'] else 'filename')
    return reason('review_' + suggestion['rule'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--live', type=Path, default=Path(os.environ['LOCALAPPDATA'])/'ComicsMeta')
    parser.add_argument('--pairs', type=int, default=8, help='Maximum near-size archive pairs to compare (0-30)')
    args = parser.parse_args(argv)
    live, out = args.live.resolve(), args.out.resolve()
    config = json.loads((live/'config.json').read_text(encoding='utf-8'))
    settings = config['automatic']
    library = Path(settings.get('library_root') or settings['root']).resolve(strict=True)
    if (not 0 <= args.pairs <= 30 or out.exists() or (CODE/'.codex'/'scratch').resolve() not in out.parents
            or any(out == p or p in out.parents for p in (live,library))):
        parser.error('Use a fresh project scratch directory outside the library and state, and 0-30 pairs.')
    out.mkdir(parents=True)
    os.environ['COMICS_META_STATE_ROOT'] = str(out/'isolated')
    import app, discovery_memory, pipeline_config
    if app.STATE_ROOT != out/'isolated':
        raise SystemExit('State isolation failed')
    counts = Counter()
    remaining = [args.pairs]
    with ExitStack() as stack:
        stack.enter_context(patch.object(pipeline_config,'load',return_value=config))
        data = live/'data'
        db = stack.enter_context(closing(readonly(data/'catalog.sqlite')))
        index = None
        pointer = data/'gcd-offline'/'current.json'
        if pointer.is_file() and pipeline_config.source_enabled('GCD offline'):
            name = json.loads(pointer.read_text(encoding='utf-8'))['index']
            if not re.fullmatch(r'index-[a-f0-9]{32}\.sqlite',name):
                raise SystemExit('Invalid index pointer')
            index = stack.enter_context(closing(readonly(pointer.parent/name)))
        memory = discovery_memory.Memory(db,library,index=index)
        scope, params = app.scope_filter(library)
        sql = """SELECT c.*, d.value FROM comics c LEFT JOIN discovery_records d USING(path)
                 WHERE c.status='missing' AND """ + scope + ' ORDER BY c.path'
        stream = stack.enter_context((out/'diagnosis.jsonl').open('x',encoding='utf-8'))
        for raw in db.execute(sql,params):
            row = dict(raw)
            previous = json.loads(row.pop('value') or '{}')
            record = classify(row,previous,memory,db,index,remaining)
            counts[record['reason']] += 1
            stream.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n')
        summary = dict(scope='Missing archives only. Local evidence at last inventory. Review leads require fresh Metron details and cover.',
                       missing=sum(counts.values()),anchor_files=memory.count,title_keys=len(memory.aliases),
                       duplicate_pairs=args.pairs-remaining[0],reasons=counts)
        (out/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
        print(json.dumps(summary))


if __name__=='__main__':
    main()
