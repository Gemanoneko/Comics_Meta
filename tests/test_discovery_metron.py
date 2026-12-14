"""No service calls. Candidate generation is exercised separately with a local GCD fixture."""
import json
from unittest.mock import patch

import app
import coverage_priority
import discovery_candidates
import metron
import pipeline_config
import research
import source_scheduling as scheduling
import test_refinement_share as share
from test_enrichment_options_20261117 import WordMetron, issue


class Discovery(share.Fixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(metron, 'token', return_value='test'))
        self.hint = self.enterContext(patch.object(discovery_candidates, 'candidate', return_value=None))
        self.cover = self.enterContext(patch.object(metron, 'verified_cover', return_value={'comparison':'aligned', 'page':2}))
        self.normal = issue(42, 'Ghost', '3', '1996-05-01', began=1995, kind='Single Issue', volume=1)
        self.run = dict(series='Ghost', number='3', year='1996', start='1995', series_id=8,
                        volume=1, rule='neighbors', url='https://www.comics.org/issue/888/')

    def lookup(self, name, *items, status='missing', old=None, change=None):
        path = str(self.root / name)
        series, number, year = app.parse_name(path)
        row = dict(path=path, series=series, number=number, year=year, status=status)
        self.fake = WordMetron(items or [self.normal])
        def request(endpoint, **params):
            answer = self.fake(endpoint, **params)
            if change:
                change(endpoint, answer)
            return answer
        with patch.object(metron, 'request', side_effect=request):
            return metron.lookup(row, old or {})

    def test_plain_yearless_only_when_unique_and_detailed(self):
        result = self.lookup('Ghost 003.cbz')
        self.assertEqual(result['match_rule'], 'unique_yearless')
        self.assertEqual(result['cover_match']['page'], 2)
        self.assertFalse(scheduling.reusable(result))
        other = issue(43, 'Ghost', '3', '2001-05-01', began=2001, kind='Single Issue')
        self.assertIsNone(self.lookup('Ghost 003.cbz', self.normal, other))
        self.assertIsNone(self.lookup('Ghost 003.cbz', change=lambda ep, a: a.update(count=2) if ep=='issue/' else None))
        self.assertIsNone(self.lookup('Ghost 003.cbz', change=lambda ep, a: a.update(cover_date='2001-05-01') if ep!='issue/' else None))
        self.assertIsNone(self.lookup('Ghost 003.cbz', issue(4, 'Ghost', '3', '1996-01-01', kind='Hardcover')))
        self.assertIsNone(self.lookup('Ghost 003.cbz', dict(self.normal, image='')))
        self.assertEqual(self.cover.call_count, 1 + 2)  # Valid result, changed details, wrong format.

    def test_missing_only_and_explicit_opt_out(self):
        for name in ('Star Wars Legends/Ghost 003.cbz', 'Ghost 003 (fr).cbz', 'Ghost v1 003.cbz',
                     'Ghost Vol 003.cbz', 'Ghost 003 (TPB).cbz'):
            self.assertIsNone(self.lookup(name), name)
        for status in ('embedded', 'tagged', 'absent', 'corrupted', 'unsupported', 'error'):
            self.assertIsNone(self.lookup('Ghost 003.cbz', status=status))
        self.assertIsNone(self.lookup('Ghost 003.cbz', old={'Publisher':'Another'}))
        with patch.object(pipeline_config, 'section', return_value={'yearless':False}):
            self.assertIsNone(self.lookup('Ghost 003.cbz'))
        self.cover.assert_not_called()

    def test_spelling_collection_and_hints_all_need_real_cover_agreement(self):
        for name, data, hint, rule in (
                ('Walking Dead 003 (2004).cbz', issue(3, 'The Walking Dead', '3', '2004-01-01'), None, 'year'),
                ('Saga v02 (2013).cbz', issue(2, 'Saga', '2', '2013-01-01', kind='Trade Paperback'), None, 'collection_label'),
                ('Ghost (003).cbz', self.normal, self.run, 'neighbors'),
                ('Ghost v1 003.cbz', self.normal, dict(self.run, rule='filename'), 'filename'),
                ('Ghost 003.cbz', self.normal, None, 'unique_yearless')):
            with self.subTest(name=name):
                self.hint.return_value = hint
                self.cover.return_value = {'comparison':'today', 'page':1}
                found = self.lookup(name, data)
                self.assertEqual(found['discovery']['rule'], rule)
                self.assertFalse(scheduling.reusable(found))
                self.cover.return_value = False
                self.assertIsNone(self.lookup(name, data))

    def test_no_other_run_or_fallback_on_conflict(self):
        self.hint.return_value = dict(self.run, start='2005')
        self.assertIsNone(self.lookup('Ghost 003.cbz'))
        self.assertEqual(self.fake.asked[0]['cover_year'], '1996')
        self.hint.return_value = dict(self.run, volume=2)
        self.assertIsNone(self.lookup('Ghost 003.cbz'))
        self.hint.return_value = {'conflict':True}
        self.assertIsNone(self.lookup('Ghost 003.cbz'))
        self.assertEqual(self.fake.asked, [])
        self.cover.assert_not_called()

    def test_range_run_id_volume_and_gcd_link_disagreement(self):
        self.assertIsNone(self.lookup('[2010 - 2012]/Ghost 003.cbz'))
        self.assertEqual(self.fake.asked, [])
        self.hint.return_value = self.run
        self.assertIsNone(self.lookup('Ghost 003.cbz', dict(self.normal, gcd_id=777)))
        self.assertIsNone(self.lookup('[2010 - 2012]/Ghost 003.cbz'))
        for override in ({'id':None}, {'id':666}, {'volume':2}):
            self.assertIsNone(self.lookup('Ghost 003.cbz', change=lambda ep, a: a.update(
                series=dict(a['series'], **override)) if ep!='issue/' else None))

    def test_matching_art_cannot_override_reprints_or_collected_editions(self):
        self.assertIsNone(self.lookup('Ghost 003.cbz', dict(self.normal, reprints=[{'id':4}])))
        self.assertIsNone(self.lookup('Ghost 003.cbz', dict(self.normal, title='Facsimile Edition')))
        for kind in ('Hardcover', 'Trade Paperback', 'Omnibus'):
            self.assertIsNone(self.lookup('Walking Dead 003 (2004).cbz',
                                          issue(3, 'The Walking Dead', '3', '2004-01-01', kind=kind)))

    def test_new_neighbors_wake_only_a_new_run_once(self):
        attempt = dict(result='no_verified_match', folder_history=5)
        previous = dict(outcome='needs_identity_lookup', source_schedule={'Metron':attempt})
        row = dict(path='Ghost (003).cbz', status='missing', _folder_history=5)
        self.hint.return_value = self.run
        self.assertFalse(coverage_priority.neighbor_retry(row, previous))
        row['_folder_history'] = 6
        self.assertTrue(coverage_priority.neighbor_retry(row, previous))
        attempt['neighbor_url'] = self.run['url']
        self.assertFalse(coverage_priority.neighbor_retry(row, previous))
        attempt.update(result='unavailable', neighbor_url=None)
        self.assertFalse(coverage_priority.neighbor_retry(row, previous))

    def test_new_rules_wake_only_missing_misses_once(self):
        attempt = dict(result='no_verified_match', next_at=500, rules=metron.rules_stamp())
        previous = dict(version=9, signature=[10, 1], retry_at=500, outcome='needs_identity_lookup',
                        unsearchable=scheduling.search_fingerprint(), source_schedule={'Metron':attempt})
        def due(missing):
            return scheduling.due(previous, [10, 1], 9, {}, now=100, missing=missing)
        self.assertFalse(due(False))
        self.assertTrue(due(True))
        attempt.update(rules=metron.rules_stamp(True))
        previous.update(unsearchable=scheduling.search_fingerprint(True))
        self.assertFalse(due(True))
        self.assertFalse(scheduling.ready('Metron', attempt, {}, 100, missing=True))
        attempt.update(result='error', rules='old')
        self.assertFalse(scheduling.ready('Metron', attempt, {}, 100, missing=True))

    def test_replacement_clears_stale_cover_and_run_but_not_ocr(self):
        path = self.root / 'Ghost 003.cbz'
        result = self.lookup(path.name)
        research.save_evidence(path, dict(result, verified_evidence={'result':result}))
        target = research.save_evidence(path, {'ocr':'kept'})
        self.assertIn('discovery', json.loads(target.read_text(encoding='utf-8')))
        research.save_evidence(path, {'provider':'GCD offline', 'fields':{'Series':'Ghost'}})
        saved = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(saved['ocr'], 'kept')
        for key in ('discovery', 'cover_match', 'match_rule', 'verified_evidence'):
            self.assertNotIn(key, saved)

    def folder_plan(self):
        import archive_conversion, automatic, cover_tasks, gcd_offline, local_model, publisher_catalogs, worker
        folder = self.root / 'Run'
        folder.mkdir()
        path = folder / 'Ghost 003.cbz'
        path.write_bytes(b'fixture')
        stat = path.stat()
        with app.db() as con:
            con.execute('INSERT INTO comics(path,root,size,mtime,series,number,year,metadata,status,seen) '
                        'VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (str(path), str(folder), stat.st_size, stat.st_mtime_ns, 'Ghost', '3', '', '{}', 'missing', 1))
        self.hint.return_value = self.run
        self.enterContext(patch.object(metron, 'request', side_effect=WordMetron([self.normal])))
        for module, name in ((app,'scan'), (archive_conversion,'one'), (worker.pause_control,'requested'),
                             (automatic.batch,'progress'), (gcd_offline,'lookup'), (research,'publisher_lookup'),
                             (research,'resolve_leads'), (local_model,'available'), (cover_tasks,'enqueue'),
                             (publisher_catalogs,'lookup'), (worker,'enqueue')):
            self.enterContext(patch.object(module, name, return_value=None))
        automatic.discover(folder)
        return [e for p in (self.fixture / 'batches').glob('*/plan.json')
                for e in json.loads(p.read_text(encoding='utf-8'))['entries']]

    def test_pass_plan_keeps_hint_and_verified_cover(self):
        entry, = self.folder_plan()
        self.assertEqual(entry['fields']['Web'], 'https://metron.cloud/issue/42/')
        self.assertEqual(entry['discovery']['gcd_url'], self.run['url'])
        self.assertEqual(entry['cover_match']['page'], 2)
        self.assertEqual(self.cover.call_count, 1)

    def test_pass_plan_never_uses_an_unverified_hint(self):
        self.cover.return_value = False
        self.assertEqual(self.folder_plan(), [])
        self.assertEqual(self.cover.call_count, 1)
