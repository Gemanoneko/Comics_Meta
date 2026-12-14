"""Read-only local hints. No network, publisher catalog or library needed."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import app
import discovery_candidates as discovery
import filename_identity
from test_worker import scratch_directory


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(scratch_directory()))
        self.enterContext(patch.object(app, 'DATA', self.root))
        self.catalog = self.enterContext(closing(sqlite3.connect(self.root / 'catalog.sqlite')))
        self.catalog.execute("CREATE TABLE comics(path TEXT UNIQUE, status TEXT, metadata TEXT)")
        root = self.root / 'gcd-offline'
        root.mkdir()
        name = 'index-' + 'a' * 32 + '.sqlite'
        (root / 'current.json').write_text(json.dumps({'index': name, 'rules': 'test'}))
        self.index = self.enterContext(closing(sqlite3.connect(root / name)))
        self.index.executescript("""
            CREATE TABLE series(id INTEGER PRIMARY KEY,name,key,sort_key,lang,year_began,year_ended,
                                issue_count,publisher,pub_type,fmt,singleton);
            CREATE TABLE issue(id INTEGER PRIMARY KEY,series_id,num_key,alt_key,num_txt,year,sale_year,
                               title,key_date,brand,barcode,isbn,variants);
            CREATE TABLE fields(issue_id,value);
        """)
        self.add_run(1, 2001)
        self.add_run(2, 2011)

    def add_run(self, identifier, start):
        self.index.execute("""INSERT INTO series VALUES
            (?, 'Example','example','example','en',?,NULL,4,'Marvel','magazine','limited',0)""",
            (identifier, start))
        for number in range(1, 5):
            self.index.execute("INSERT INTO issue VALUES (?,?,?,'',?,?,?,'','','','','',0)",
                               (identifier * 10 + number, identifier, str(number), str(number),
                                start + number - 1, start + number - 1))
        self.index.commit()

    def anchor(self, number, year, *, folder='Run', name=None, status='tagged'):
        p = self.root / folder / (name or f'Example {number}.cbz')
        md = json.dumps({'Series': 'Example', 'Number': str(number), 'Year': str(year)})
        self.catalog.execute('INSERT INTO comics VALUES (?,?,?)', (str(p), status, md))
        self.catalog.commit()

    def row(self, name='Example 3', folder='Run'):
        path = self.root / folder / (name + '.cbz')
        s, n, y = filename_identity.parse_name(path)
        return dict(path=str(path), series=s, number=n, year=y, status='missing')

    def test_two_other_issues_supply_run_but_not_year(self):
        self.anchor(1, 2001)
        self.anchor(2, 2002)
        expected = dict(series='Example', number='3', year='2003', start='2001', series_id=1, format='issue',
                        rule='neighbors', volume=None, url='https://www.comics.org/issue/13/')
        self.assertEqual(discovery.candidate(self.row(), {}), expected)
        self.assertEqual(discovery.candidate(self.row('Example (03)'), {}), expected)
        self.assertEqual(discovery.candidate(self.row('Example 03 - The Book of Life'), {}), expected)
        self.assertIsNone(discovery.candidate(self.row(), {}, neighbors=False))
        self.assertIsNone(discovery.candidate(self.row('Example (03)'), {}, filenames=False))

    def test_anchors_must_have_distinct_numbers_same_folder_and_verified_status(self):
        self.anchor(1, 2001)
        self.anchor(1, 2001, name='Example 001.cbz')
        self.anchor(2, 2002, folder='Run/Other')
        self.anchor(2, 2002, folder='Run2')
        self.anchor(2, 2002, name='Example v2 002.cbz')
        self.anchor(2, 2002, status='embedded')
        self.assertEqual(discovery.candidate(self.row(), {}), {'conflict': True})

    def test_duplicate_number_in_same_folder_refuses_even_when_missing(self):
        self.anchor(3, 2003, name='Example v2 #03.cbz', status='missing')
        row = self.row('Example v2 003')
        self.index.execute('DELETE FROM series WHERE id=2')
        self.index.commit()
        self.assertEqual(discovery.candidate(row, {}, neighbors=False), {'conflict': True})
        self.assertEqual(discovery.candidate(self.row('Example v1 003'), {})['volume'], 1)

    def test_read_only_pilot_connections_check_same_folder_duplicates(self):
        self.anchor(3, 2003, name='Example (003).cbz', status='missing')
        self.index.row_factory = sqlite3.Row
        self.index.execute('PRAGMA query_only=ON')
        self.catalog.execute('PRAGMA query_only=ON')
        with patch.object(app, 'DATA', self.root/'isolated-state'):
            result = discovery.candidate(self.row(), {}, catalog_db=self.catalog, index=self.index)
        self.assertEqual(result, {'conflict': True})

    def test_strong_run_does_not_override_explicit_issue_year(self):
        self.anchor(1, 2001)
        self.anchor(2, 2002)
        self.assertEqual(discovery.candidate(self.row('Example (3) (2013)'), {}), {'conflict': True})

    def test_conflicting_runs_and_dates_block_fallback(self):
        self.anchor(1, 2001)
        self.anchor(2, 2002)
        self.anchor(4, 2014)
        self.assertEqual(discovery.candidate(self.row(), {}), {'conflict': True})
        self.assertEqual(discovery.candidate(self.row('Example 3 (2003) [2013]'), {}), {'conflict': True})

    def test_filename_requires_unique_issue_run_and_respects_switches(self):
        for name in ('Example (03)', 'Example 3 - The Title', 'Example v2 003'):
            with self.subTest(name=name):
                self.assertEqual(discovery.candidate(self.row(name), {}), {'conflict': True})
                row = self.row(name, 'Example [2010 - 2015]')
                found = discovery.candidate(row, {}, neighbors=False)
                self.assertEqual(found['rule'], 'filename')
                self.assertEqual(found['year'], '2013')
                self.assertEqual(found['start'], '2011')
                self.assertEqual(found['volume'], 2 if 'v2' in name else None)
                self.assertIsNone(discovery.candidate(row, {}, filenames=False))
        self.assertIsNone(discovery.candidate(self.row('Example (03)', 'Example [2004 - 2009]'), {}))

    def test_existing_gcd_and_populated_metadata_remain_untouched(self):
        self.assertIsNone(discovery.candidate(self.row('Example v2 3 (2013)'), {}))
        row = self.row('Example (3) (2013)')
        self.assertEqual(discovery.candidate(row, {})['year'], '2013')
        self.assertIsNone(discovery.candidate(row, {'Series': 'Example'}))
        self.assertIsNone(discovery.candidate(dict(row, series='Different'), {}))
        self.assertIsNone(discovery.candidate(dict(row, status='tagged'), {}))
        self.assertIsNone(discovery.candidate(self.row('Example (3) (2013)', 'Star Wars Legends'), {}))

    def test_ineligible_formats_missing_index_and_incomplete_issue_dates(self):
        for name in ('Example TPB (3)', 'Example Volume 3', 'Example Chapter 3', 'Example Annual (3)'):
            self.assertIsNone(discovery.candidate(self.row(name, 'Run [2010 - 2015]'), {}))
        row = self.row('Example (3) (2013)')
        with patch.object(discovery.gcd_offline, 'current', return_value=None):
            self.assertIsNone(discovery.candidate(row, {}))
        self.index.execute('UPDATE issue SET year=NULL WHERE id=23')
        self.index.commit()
        self.assertIsNone(discovery.candidate(row, {}))
