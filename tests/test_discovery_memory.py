import json
import sqlite3
import zipfile
from unittest.mock import patch

import app
import discovery_memory as memory
import metron
import pipeline_config
import restricted_cover
import source_scheduling
import test_refinement_share as share
from test_enrichment_options_20261117 import WordMetron, issue


class LocalEvidence(share.Fixture):
    def setUp(self):
        super().setUp()
        with app.db() as db:
            self.catalog = memory.Memory(db,self.root)
        self.target = self.archive('Short 003 (1996).cbz')
        self.a = self.anchor(1)
        self.b = self.anchor(2)
        self.catalog.aliases['short'] = [self.a,self.b]

    def archive(self,name,middle=b'b'):
        path = self.root / name
        with zipfile.ZipFile(path,'w') as archive:
            for i,data in enumerate([b'a',middle,b'c']):
                archive.writestr(str(i)+'.jpg',data)
        series,number,year = app.parse_name(str(path))
        return dict(path=str(path),series=series,number=number,year=year,status='missing',
                    size=path.stat().st_size,mtime=path.stat().st_mtime_ns,metadata='{}')

    def anchor(self,n,middle=b'b'):
        item = self.archive(f'Ghost {n:03d} (1996).cbz',middle)
        item.update(series='Ghost',number=str(n),year='1996',start='1995',metron_series_id=7,
                    metron_issue_id=n,aliases={'short','ghost'},volume=1)
        return item

    def test_alias_two_other_issues_single_run(self):
        evidence = self.catalog.suggest(self.target)
        self.assertEqual(memory.confirm(self.target,evidence)['metron_series_id'],7)
        self.b.update(metron_series_id=8)
        self.assertIsNone(self.catalog.suggest(self.target))
        self.b.update(metron_series_id=7,number='3')
        self.assertIsNone(self.catalog.suggest(self.target))

    def test_never_copy_an_anchor_year(self):
        target = self.archive('Short 003.cbz')
        with patch.object(self.catalog,'issue_year',return_value=''):
            self.assertIsNone(self.catalog.suggest(target))
        with patch.object(self.catalog,'issue_year',return_value='1997'):
            self.assertEqual(self.catalog.suggest(target)['year'],'1997')

    def test_one_different_page_blocks_even_with_alias(self):
        for middle in [b'x',b'b']:
            self.catalog.by_number['3'] = [self.anchor(3,middle)]
            hint = memory.confirm(self.target,self.catalog.suggest(self.target))
            if middle == b'x':
                self.assertIsNone(hint)
            else:
                self.assertEqual(hint['metron_issue_id'],3)
                self.assertEqual(hint['rule'],'duplicate_pages')

    def test_no_preview_provider_calls_and_no_default_opt_in(self):
        self.assertFalse(pipeline_config.memory_mode())
        evidence = self.catalog.suggest(self.target)
        with patch.object(metron,'lookup') as lookup,patch.object(metron,'discovery_hint',return_value=None):
            self.assertEqual(memory.run(self.target,(evidence,[]),'preview')[1]['outcome'],'review_only')
            lookup.assert_not_called()

    def test_catalog_prefix_does_not_authorize_outside_file(self):
        self.catalog.by_number['3'] = [self.anchor(3)]
        evidence = self.catalog.suggest(self.target)
        outside = self.fixture / 'other.cbz'
        outside.touch()
        evidence['possible'][0].update(path=str(outside))
        with patch.object(memory,'pages') as pages:
            self.assertIsNone(memory.confirm(self.target,evidence))
            pages.assert_not_called()

    def test_prior_printed_conflict_blocks_memory(self):
        previous = dict(late_discovery=dict(signature=[self.target['size'],self.target['mtime']],
                                            clues={'number':'71','year':'1971'}))
        with patch.object(memory,'catalog') as catalog:
            self.assertIsNone(memory.pending(self.target,previous,{},'write',0))
            catalog.assert_not_called()

    def test_stale_index_cannot_supply_evidence(self):
        with patch.object(memory,'_index',None),patch.object(app,'live_root',return_value=str(self.root)):
            self.assertIsNotNone(memory.catalog(10))
            self.assertIsNone(memory.catalog(11))

    def test_targeted_retry_and_offline_lock(self):
        with patch.object(memory.late_discovery,'eligible',return_value=True),patch.object(memory,'catalog',return_value=self.catalog) as catalog:
            pending = memory.pending(self.target,{}, {},'write',1)
            previous = dict(discovery_memory=dict(stamp=pending[1]))
            self.assertIsNone(memory.pending(self.target,previous,{},'write',2))
            self.a['mtime'] += 1
            self.assertTrue(memory.pending(self.target,previous,{},'write',2))
            catalog.side_effect = sqlite3.OperationalError('locked')
            self.assertIsNone(memory.pending(self.target,previous,{},'write',2))

    def test_pin_metron_ids_and_require_real_cover(self):
        item = issue(3,'Ghost','3','1996-05-01',began=1995,kind='Single Issue',volume=1)
        item['series'].update(id=7,language='en')
        hint = memory.confirm(self.target,self.catalog.suggest(self.target))
        with patch.object(metron,'token',return_value='test'),patch.object(metron,'request',side_effect=WordMetron([item])),patch.object(metron,'verified_cover',return_value=False) as cover:
            self.assertIsNone(metron.lookup(self.target,{},followup=hint))
            cover.return_value = {'comparison':'aligned','page':1}
            self.assertTrue(metron.lookup(self.target,{},followup=hint))
            for bad in [dict(metron_series_id=8),dict(metron_issue_id=42)]:
                self.assertIsNone(metron.lookup(self.target,{},followup=dict(hint,**bad)))

    def test_orb_gated_and_reuses_primary(self):
        row = self.archive('Ghost 003 (1996).cbz')
        item = issue(3,'Ghost','3','1996-05-01',began=1995,kind='Single Issue',volume=1)
        hint = dict(series='Ghost',number='3',year='1996',start='1995',series_id=8,
                    volume=1,rule='neighbors',url='https://www.comics.org/issue/888/')
        def miss(path,url,*,retain=None):
            if retain is not None:
                retain[url] = b'cover'
            return False
        with patch.object(metron,'token',return_value='test'),patch.object(metron,'request',side_effect=WordMetron([item])),patch.object(metron,'verified_cover',side_effect=miss),patch.object(metron,'discovery_hint',return_value=hint),patch.object(restricted_cover,'verify',return_value={'comparison':'restricted_orb','page':1}) as verify:
            self.assertFalse(pipeline_config.matching('restricted_orb'))
            (self.fixture/'config.json').write_text(json.dumps({'matching':{'restricted_orb':True}}))
            self.assertIsNone(metron.lookup(row,{}))
            hint.update(format='issue')
            self.assertIsNone(metron.fallback_identity(dict(path='Ghost Raw Cut Edition.cbz'),'Ghost','3','1996','neighbors',hint))
            verify.assert_not_called()
            review = {}
            self.assertIsNone(metron.lookup(row,{},review=review))
            self.assertEqual(review, dict(comparison='restricted_orb', issue_id=3, outcome='review_only',
                                          rule='neighbors',page=1))
            self.assertIsNone(metron.lookup(row,{}))
            self.assertEqual(verify.call_args.args[1],b'cover')
            self.assertFalse(source_scheduling.reusable(dict(provider='Metron',cover_match=review)))
            item['series'].update(id=7,language='en')
            with patch.object(metron,'request',side_effect=WordMetron([item])),patch.object(
                    metron,'discovery_hint',return_value=None),patch.object(pipeline_config,'memory_mode',return_value='write'):
                evidence = self.catalog.suggest(self.target)
                result, record = memory.run(self.target,(evidence,[]),'write')
                self.assertIsNone(result)
                self.assertEqual(record['outcome'],'review_only')
                self.assertEqual(record['cover_review']['rule'],'verified_alias')
                self.assertNotIn('fields',record)
