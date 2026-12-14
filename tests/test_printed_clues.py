"""Synthetic CBZs only. Local inference never contacts the workstation's model."""
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image
import local_model
import pause_control
import printed_clues as clues
from test_review_050_fixes import EPS, huge_png, no_ghostscript
from test_worker import scratch_directory


def page(code=None, rotated=False):
    # Independent bit-level encoder for UPC-A (all A) and ISBN (ABBABA).
    bits = '00000000000'
    if code:
        a = ('0001101', '0011001', '0010011', '0111101', '0100011',
             '0110001', '0101111', '0111011', '0110111', '0001011')
        parity = {'0':'AAAAAA', '9':'ABBABA'}[code[0]]
        inverse = str.maketrans('10','01')
        left = ''.join(a[int(c)] if group == 'A' else a[int(c)].translate(inverse)[::-1]
                       for c, group in zip(code[1:7], parity))
        right = ''.join(a[int(c)].translate(inverse) for c in code[7:])
        bits += '101' + left + '01010' + right + '101' + '00000000000'
    strip = bytes(0 if c == '1' else 255 for c in bits for _ in range(3))
    image = Image.frombytes('L', (len(strip), 40), strip * 40)
    if rotated:
        image = image.transpose(Image.Transpose.ROTATE_90)
    encoded = io.BytesIO()
    image.save(encoded, 'PNG')
    return encoded.getvalue()


class PrintedClues(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(scratch_directory())) / 'Example.cbz'
        self.check = self.enterContext(patch.object(clues.research_runtime, 'research_checkpoint'))

    def write(self, *pages):
        with zipfile.ZipFile(self.path, 'w') as archive:
            for i, data in enumerate(pages):
                archive.writestr(f'{i}.png', data)

    def test_gtin(self):
        self.assertEqual(clues.normalize_gtin('0-306-40615-2'), '9780306406157')
        self.assertEqual(clues.normalize_gtin('0-8044-2957-X'), '9780804429573')
        self.assertEqual(clues.normalize_gtin('036000291452'), '0036000291452')
        self.assertEqual(clues.normalize_gtin('4006381333931'), '4006381333931')
        for value in ('0-306-40615-3', '9780306406156', '036000291453', '000000000000', '', None):
            self.assertIsNone(clues.normalize_gtin(value))

    def test_scan_bookland_and_upc(self):
        self.write(page('0036000291452'), page(), page(), page(), page(), page('9780306406157', rotated=True))
        before = self.path.read_bytes()
        with patch.object(local_model, 'available') as available:
            result = clues.read(self.path)
        available.assert_not_called()
        self.assertEqual(result['isbn'], '9780306406157')
        self.assertEqual(result['upc'], '036000291452')
        self.assertEqual(result['origins']['isbn'], ['barcode'])
        self.assertEqual(result['pages'], [1, 2, 3, 4, 6])
        self.assertEqual(before, self.path.read_bytes())

    def test_bad_checksum_ignored_and_conflicts_withheld(self):
        self.write(page('9780306406156'))
        self.assertEqual(clues.read(self.path)['outcome'], 'empty')
        self.write(page('9780306406157'))
        saved = {'credits_reading': {'indicia': 'ISBN-10: 0-8044-2957-X'}}
        result = clues.read(self.path, saved=saved)
        self.assertEqual(result['conflicts'], ['isbn'])
        self.assertNotIn('isbn', result)
        self.assertEqual(result['outcome'], 'conflict')

    def test_local_response_fields_and_page_limit(self):
        self.write(*([page()]*8))
        reading = dict(series='Example', number='7', volume='1', year='2004',
                       publisher='https://untrusted.invalid', isbn='0-306-40615-2', upc='036000291453')
        reply = json.dumps({'message': {'content': json.dumps(reading)}}).encode()
        with patch.object(local_model, 'available', return_value=True), \
                patch.object(local_model, 'credits_response', return_value=reply) as send:
            result = clues.read(self.path, use_model=True)
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(len(body['messages'][1]['images']), 4)
        self.assertTrue(result['model_read'])
        self.assertEqual(result['isbn'], '9780306406157')
        self.assertEqual(result['series'], 'Example')
        self.assertEqual(result['origins']['number'], ['model'])
        self.assertNotIn('upc', result)
        self.assertNotIn('publisher', result)

    def test_inference_failure_preserves_barcode(self):
        self.write(page(), page('9780306406157'))
        with patch.object(local_model, 'available', return_value=True), \
                patch.object(local_model, 'credits_response', side_effect=TimeoutError()):
            result = clues.read(self.path, use_model=True)
        self.assertFalse(result['model_read'])
        self.assertEqual(result['isbn'], '9780306406157')

    def test_pause_propagates(self):
        self.write(page(), page())
        self.check.side_effect = [None, pause_control.PauseRequested()]
        with self.assertRaises(pause_control.PauseRequested):
            clues.read(self.path, use_model=True)

    def test_malformed_pages(self):
        self.write(EPS, huge_png(), b'torn')
        with no_ghostscript(self):
            self.assertEqual(clues.read(self.path)['outcome'], 'unreadable')
        self.write(EPS, page('9780306406157'))
        self.assertEqual(clues.read(self.path)['pages'], [2])
