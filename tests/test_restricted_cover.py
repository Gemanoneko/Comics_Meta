"""Contract and controls for the single-issue cover fallback."""
import io
import random
import sys
import unittest
from unittest.mock import patch

from PIL import Image

import restricted_cover as orb


class RestrictedCoverTests(unittest.TestCase):
    def setUp(self):
        self.local = dict(series='Novel Name', number='007', year=2001, start=2000,
                          format='issue', volume=2, series_id=52, issue_id=13)
        self.series = dict(name='Novel Name', series_type={'name':'Limited Series'}, id=52,
                           year_began=2000, volume=2, language='en')
        self.detail = dict(id=13, series=self.series, number='7', cover_date='2001-01-01',
                           reprints=[], variants=[])

    def test_single_issue_bound_to_independent_run(self):
        self.assertTrue(orb.eligible(self.local, self.detail))
        for key, value in [('number', '7A'), ('number', 8), ('year', 2002), ('start', ''),
                           ('start', 1999), ('volume', 3), ('series_id', 51), ('issue_id', 14),
                           ('series', 'Novel Names'), ('format', 'book'), ('title', 'Variant cover'),
                           ('title', 'Novel Name 7 (Reprint)'), ('conflict', True)]:
            with self.subTest(key=key, value=value):
                self.assertFalse(orb.eligible({**self.local, key:value}, self.detail))

    def test_unknown_format_collection_variant_and_reprint_fail_closed(self):
        for series in [dict(self.series, series_type={'name':kind})
                       for kind in ['Trade Paperback', 'Hardcover', 'One-Shot', '', None]]:
            self.assertFalse(orb.eligible(self.local, dict(self.detail, series=series)))
        for change in [dict(series=dict(self.series, language='fr')), dict(series=None),
                       dict(cover_date='2001-02-31'), dict(cover_date='2001'), dict(variants=None),
                       dict(variants=[{}]), dict(reprints=[{'id':12}]), dict(title='Second printing')]:
            self.assertFalse(orb.eligible(self.local, dict(self.detail, **change)))
        for key in ('reprints', 'variants', 'number', 'series', 'id', 'cover_date'):
            self.assertFalse(orb.eligible(self.local, {k:v for k,v in self.detail.items() if k != key}))

    def test_fixed_thresholds(self):
        self.assertTrue(orb.accepted((200, .8, 10)))
        for score in ((199, 1, 16), (460, .799, 14), (445, .991, 9)):
            self.assertFalse(orb.accepted(score))

    def test_explicit_switch_and_edition_before_page_one(self):
        with patch.object(orb.reverse_image, 'cover', return_value=(b'local', '', '')) as read, \
                patch.object(orb, 'compare', return_value=True) as compare:
            self.assertIsNone(orb.verify('book.cbz', b'other', self.local, self.detail))
            self.assertIsNone(orb.verify('book.cbz', b'other', dict(self.local,year=2025), self.detail, enabled=True))
            read.assert_not_called()
            match = orb.verify('book.cbz', b'other', self.local, self.detail, enabled=True)
            self.assertEqual(match, {'comparison':'restricted_orb','page':1})
            read.assert_called_once_with('book.cbz', 0)
            compare.assert_called_once_with(b'local', b'other')

    @staticmethod
    def sample(seed):
        image = Image.frombytes('L', (550, 800), random.Random(seed).randbytes(550*800))
        buf = io.BytesIO()
        image.save(buf, format='PNG')
        return buf.getvalue()

    def test_broken_or_unavailable_matcher_has_no_vote(self):
        raw = self.sample(1)
        with patch.dict(sys.modules, {'cv2':None}):
            self.assertFalse(orb.compare(raw, raw))
        self.assertIsNone(orb.features(b'broken'))
        with patch.object(orb.reverse_image, 'COVER_BYTES', 100):
            self.assertIsNone(orb.features(raw))

    def test_native_comparison_positive_and_negative(self):
        try:
            import cv2
            import numpy
        except ImportError:
            self.skipTest('Optional native comparator absent from development interpreter')
        raw = self.sample(1)
        self.assertTrue(orb.compare(raw, raw))
        self.assertFalse(orb.compare(raw, self.sample(2)))
