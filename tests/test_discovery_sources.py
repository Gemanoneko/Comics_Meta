"""Phase five. All online dependencies are simulated."""
import sqlite3
import unittest
from unittest.mock import patch

import discovery_sources as sources


class DiscoverySources(unittest.TestCase):
    def setUp(self):
        self.index = sqlite3.connect(':memory:')
        self.addCleanup(self.index.close)
        self.index.executescript("""
            CREATE TABLE series(id, name, year_began, publisher, pub_type, fmt, key, sort_key, lang);
            CREATE TABLE issue(id, series_id, num_txt, year, isbn, barcode);
            INSERT INTO series VALUES (1,'Saga',2012,'Image','book','Collected Series','saga','saga','en');
            INSERT INTO issue VALUES (1015888,1,'1',2012,'1607066017','');
            INSERT INTO series VALUES (2,'Example',1996,'DC','magazine','ongoing','example','example','en');
            INSERT INTO issue VALUES (22,2,'2',1997,'','03600029145200002');
        """)
        self.index.execute('PRAGMA query_only=ON')
        self.row = dict(status='missing', path='Saga Vol 1.cbz')
        self.code = {'isbn':'9781607066019'}
        self.get = self.enterContext(patch.object(sources, '_get'))
        self.diag = {}

    def call(self, **kwargs):
        return sources.candidates(self.row, self.code, diagnostics=self.diag, index=self.index, **kwargs)

    def test_exact_isbn10_yields_only_search_hint(self):
        hint, = self.call(online=True)
        self.assertEqual((hint['series'], hint['publisher'], hint['number'], hint['year'], hint['format']),
                         ('Saga','Image','1','2012','book'))
        self.assertEqual(hint['isbn'], self.code['isbn'])
        self.assertNotIn('fields', hint)
        self.get.assert_not_called()

    def test_evidence_conflict_stops_before_online(self):
        for k, v in [('year','2017'), ('publisher','DC'), ('conflicts',['year']), ('volume','2'),
                     ('isbn','9781607066018'), ('ean','0036000291452')]:
            self.code = {'isbn':'9781607066019',k:v}
            self.assertEqual(self.call(online=True), [])
            self.assertEqual(self.diag[sources.GCD], 'conflict')
        self.get.assert_not_called()

    def test_upc_supplement_and_ambiguity(self):
        self.row.update(path='Example 002.cbz')
        self.code = {'upc':'036000291452'}
        self.assertEqual(self.call()[0]['url'], 'https://www.comics.org/issue/22/')
        self.index.execute('PRAGMA query_only=OFF')
        self.index.execute("INSERT INTO issue VALUES (23,2,'3',1997,'','03600029145200003')")
        self.index.execute('PRAGMA query_only=ON')
        self.assertEqual(self.call(), [])
        self.assertEqual(self.diag[sources.GCD], 'ambiguous')

    def test_open_library_preview_must_echo_exact_isbn(self):
        self.code = {'isbn':'9781607066927'}
        self.row.update(path='Saga Vol 2.cbz')
        self.get.return_value = dict(title='Saga',subtitle='Volume Two',key='/books/OL123M',
                                     isbn_13=['9781607066927'], publishers=['Image Comics'], publish_date='2013')
        self.assertEqual(self.call(), [])
        self.get.assert_not_called()
        self.assertEqual(self.call(online=True)[0]['number'],'2')
        self.get.assert_called_once_with(sources.ISBN, 'https://openlibrary.org/isbn/9781607066927.json')
        self.get.return_value.update(isbn_13=['9781607066019'])
        self.assertEqual(self.call(online=True), [])
        self.get.side_effect = TimeoutError()
        self.assertEqual(self.call(online=True), [])
        self.assertEqual(self.diag[sources.ISBN],'error')

    def test_private_names_floppies_and_metadata_never_sent(self):
        for name in ('my private data v03.cbz', 'Gantz 01.cbz', 'Gantz v03 01.cbz',
                     'Gantz v03 (fr).cbz', 'Gantz v03 (Omnibus).cbz'):
            self.row.update(path=name)
            self.assertIsNone(sources.manga_match(self.row, {}, online=True))
        self.row.update(path='Gantz v03.cbz',status='tagged')
        self.assertIsNone(sources.manga_match(self.row, {}, online=True))
        self.assertEqual(self.call(online=True), [])
        self.get.assert_not_called()

    def test_manga_requires_matching_edition_and_real_cover(self):
        self.row.update(path='private/Gantz v03.cbz')
        ref = dict(id=42, state='active', type='manga', title='Gantz')
        image = dict(series_id=42, type='volume', language='en', index_numeric=3,
                     image=dict(raw=dict(url='https://images.mangabaka.dev/abc/12')))
        for match in (False, {'comparison':'aligned','page':1}):
            self.get.side_effect = [dict(data=[ref]),dict(data=[image]),b'cover']
            with patch.object(sources.cover_match, 'archive_match', return_value=match) as verify:
                result = sources.manga_match(self.row, {}, diagnostics=self.diag, online=True)
                verify.assert_called_once_with(self.row['path'],b'cover')
            self.assertEqual(bool(result),bool(match))
            if result:
                self.assertEqual(result['number'],'3')
                self.assertIn('CC BY-NC-SA', result['attribution'])
        self.assertNotIn('private', str(self.get.call_args_list))
        image['image']['raw']['url'] += '.jpg'
        self.get.side_effect = [dict(data=[ref]),dict(data=[image]),b'jpeg']
        with patch.object(sources.cover_match,'archive_match',return_value={'comparison':'today','page':1}):
            self.assertEqual(sources.manga_match(self.row, {}, online=True)['number'],'3')
        for changes in (dict(language='ja'), dict(index_numeric=4), dict(note='Omnibus'),
                        dict(image=dict(raw=dict(url='https://images.mangabaka.dev/abc/12.jpg.exe'))),
                        dict(image=dict(raw=dict(url='https://untrusted.org/ab')))):
            self.get.side_effect = [dict(data=[ref]),dict(data=[dict(image,**changes)])]
            self.assertIsNone(sources.manga_match(self.row, {}, online=True))
        self.get.side_effect = [dict(data=[ref,ref])]
        self.assertIsNone(sources.manga_match(self.row, {}, diagnostics=self.diag, online=True))
        self.assertEqual(self.diag[sources.MANGA], 'ambiguous')
