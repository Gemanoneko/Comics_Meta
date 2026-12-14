"""Offline tests for the last-resort pass. Real discovery and Metron verification, synthetic answers."""
import json
from unittest.mock import patch

import app
import discovery_sources
import late_discovery as late
import metron
import pause_control
import pipeline_config
import printed_clues
import test_refinement_share as share
from test_enrichment_options_20261117 import WordMetron, issue


class LateDiscovery(share.Fixture):
    def setUp(self):
        super().setUp()
        path = self.root / 'Example 003.cbz'
        path.write_bytes(b'fixture')
        stat = path.stat()
        self.row = dict(path=str(path), size=stat.st_size, mtime=stat.st_mtime_ns, status='missing',
                        metadata='{}', series='Example', number='3', year='')
        self.options = dict(mode='preview', online=False, use_model=False)
        self.schedule = {source:{'result':'no_verified_match'} for source in late.PRIMARY}
        self.data = issue(3, 'Example', '3', '2001-05-01', began=2000, kind='Single Issue')
        self.data['series']['language'] = 'en'
        self.read = self.enterContext(patch.object(printed_clues,'read',return_value=dict(
            outcome='read',series='Example',number='3',year='2001',model_read=False,pages=[1,2])))
        self.enterContext(patch.object(metron,'token',return_value='synthetic'))
        self.ask = self.enterContext(patch.object(metron,'request',side_effect=WordMetron([self.data])))
        self.cover = self.enterContext(patch.object(metron,'verified_cover',return_value={'comparison':'today','page':1}))

    def enable(self, **options):
        self.options.update(options)
        (self.fixture/'config.json').write_text(json.dumps({'late_discovery':self.options}),encoding='utf-8')

    def test_defaults_and_misses_only(self):
        self.assertIsNone(pipeline_config.late_discovery())
        self.enable()
        self.assertTrue(late.due(self.row, {}, self.schedule, self.options, 1))
        for status in ('embedded','tagged','absent','unsupported'):
            self.assertFalse(late.due(dict(self.row,status=status),{},self.schedule,self.options,1))
        for prev in ({'hold':True},{'conflict_issue':True},{'dead_link':'1'}):
            self.assertFalse(late.due(self.row,prev,self.schedule,self.options,1))
        for result in ('unavailable','error','verified'):
            self.assertFalse(late.due(self.row,{},dict(self.schedule, Metron={'result':result}),self.options,1))

    def test_preview_records_proof_without_result_or_automatic_replay(self):
        self.enable()
        result, rec = late.run(self.row, {}, {}, self.options)
        self.assertIsNone(result)
        self.assertEqual(rec['sources']['Metron'],'offline')
        self.ask.assert_not_called()
        self.enable(online=True)
        result, rec = late.run(self.row, {'late_discovery':rec}, {}, self.options)
        self.assertIsNone(result)
        self.assertEqual(rec['issue_id'], 3)
        self.assertEqual(rec['cover']['page'], 1)
        self.assertFalse(late.due(self.row,{'late_discovery':rec},self.schedule,self.options,1))
        self.enable(mode='write',online=False)
        self.assertTrue(late.due(self.row,{'late_discovery':rec},self.schedule,self.options,1))
        result, _ = late.run(self.row, {'late_discovery':rec}, {}, self.options)
        self.assertEqual(result['fields']['Web'], 'https://metron.cloud/issue/3/')
        self.assertEqual(self.read.call_count,1)
        self.assertEqual(self.cover.call_count,2)
        self.cover.return_value=False
        self.assertIsNone(late.run(self.row, {}, {}, self.options)[0])

    def test_conflicts_do_not_authorize_fields(self):
        self.enable(mode='write')
        for changes in (dict(series='Other'),dict(number='2'),dict(conflicts=['volume'])):
            self.read.return_value=dict(outcome='read',year='2001',**changes)
            result, rec = late.run(self.row, {}, {}, self.options)
            self.assertIsNone(result)
            self.assertIn('reason', rec['review'])
        self.ask.assert_not_called()

    def test_printed_number_and_date_must_agree_with_filename_and_run(self):
        for name, number in (('Conan the Barbarian (11).cbz','71'), ('Misty 007.cbz','1'),
                             ('Example 003 - Words.cbz','4'), ('[2003 - 2007]/Example 003.cbz','3')):
            path = self.root / name
            s, n, y = app.parse_name(path)
            row = dict(self.row,path=str(path),series=s,number=n,year=y)
            self.assertIsNone(late.query(row,dict(year='1971',number=number),[]),name)
        self.assertIsNone(late.query(dict(self.row,series='Deliberate override'),dict(year='2001'),[]))

    def test_collection_label_is_edition_number_and_subtitle_must_agree(self):
        name = 'Saga v02 - The Return (2013).cbz'
        series, number, year = app.parse_name(name)
        row = dict(self.row,path=name,series=series,number=number,year=year)
        evidence = dict(source='GCD offline', series='Saga', number='2', year='2013', format='book', isbn='9781607066927')
        hint = late.query(row, dict(isbn=evidence['isbn'],volume='2'), [evidence])
        self.assertIsNone(hint['volume'])
        self.assertEqual(hint['number'],'2')
        detail = issue(1,'Saga','2','2013-05-05',kind='Trade Paperback',volume=1,title='Another Story')
        detail['series']['language']='en'
        detail['isbn']=evidence['isbn']
        self.assertFalse(late.detail_agrees(hint,detail))
        self.assertTrue(late.detail_agrees(hint,dict(detail,title='The Return')))

    def test_preview_cannot_wake_parked_miss(self):
        import coverage_priority, source_scheduling
        self.enable()
        previous = dict(version=9,signature=[self.row['size'],self.row['mtime']],outcome='needs_identity_lookup',
                        unsearchable=source_scheduling.search_fingerprint(True),source_schedule=self.schedule)
        self.assertFalse(coverage_priority.lookup_flags(self.row,previous,{},9,{},100)[0])

    def test_identifier_and_catalog_still_need_independent_detail(self):
        self.enable(mode='write')
        self.read.return_value=dict(outcome='read',upc='036000291452')
        hint = dict(series='Example', number='3', year='2001', start='2000', source='GCD offline',
                    url='https://www.comics.org/issue/13/', format='issue', upc='036000291452')
        with patch.object(discovery_sources, 'candidates', return_value=[hint]):
            self.assertIsNone(late.run(self.row, {}, {}, self.options)[0])
            self.data['upc']='036000291452'
            result, _ = late.run(self.row, {}, {}, self.options)
            self.assertEqual(result['match_rule'],'printed_identifier')
            self.data['gcd_id']=99
            self.assertIsNone(late.run(self.row, {}, {}, self.options)[0])

    def test_paused_or_changed_file_never_reaches_lookup(self):
        with patch.object(pause_control,'requested',return_value=True):
            with self.assertRaises(pause_control.PauseRequested):
                late.run(self.row, {}, {}, self.options)
        result, rec = late.run(dict(self.row,size=0), {}, {}, self.options)
        self.assertIsNone(result)
        self.assertEqual(rec['clues']['outcome'],'changed')
        self.ask.assert_not_called()

    def test_neighbor_start_is_required_even_if_the_printed_clue_has_none(self):
        self.enable(mode='write')
        other = dict(series='Example',number='3',year='2001',start='1998',rule='neighbors')
        with patch.object(metron,'discovery_hint',return_value=other):
            self.assertIsNone(late.run(self.row, {}, {}, self.options)[0])
        self.cover.assert_not_called()
        with patch.object(metron,'discovery_hint',return_value={'conflict':True}):
            result, rec = late.run(self.row, {}, {}, self.options)
            self.assertIsNone(result)
            self.assertIn('duplicate', rec['review']['reason'])

    def test_manga_remains_review_only(self):
        self.enable(online=True)
        self.read.return_value=dict(outcome='empty')
        candidate=dict(series='Example',number='3',url='https://mangabaka.org/manga/1',cover_match={'page':1})
        with patch.object(discovery_sources,'manga_match',return_value=candidate):
            result, rec = late.run(self.row, {}, {}, self.options)
        self.assertIsNone(result)
        self.assertEqual(rec['review']['MangaBaka'],candidate)

    def test_publisher_uses_enabled_numbered_catalog_only(self):
        import publisher_catalogs
        hint=dict(series='Example',number='3',year='2001',publisher='Dark Horse Comics',format='issue')
        with patch.object(publisher_catalogs,'lookup',return_value={'fields':{'Number':'3'}}) as lookup:
            late.publisher_preview(self.row,hint,{})
            lookup.assert_not_called()
            with patch.object(pipeline_config,'source_enabled',return_value=True):
                diagnostics = {}
                late.publisher_preview(self.row,hint,diagnostics)
                self.assertEqual(diagnostics,{'Dark Horse':'verified_cover'})
                self.assertEqual(lookup.call_args.args[1]['Year'],'2001')
