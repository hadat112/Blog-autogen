import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'translate_io.py'


class TranslateIOTests(unittest.TestCase):
    def test_extract_and_assemble_preserves_hr_and_inline_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'source.json'
            src.write_text(json.dumps({
                'title': 'Hola',
                'content': '<p>Uno <strong>dos</strong>.</p>\n<hr/>\n<p>Tres.</p>',
                'format': 'html',
                'image_url': 'https://example.com/a.jpg',
                'source_url': 'https://example.com/post',
            }), encoding='utf-8')
            compact = root / 'compact.json'
            manifest = root / 'compact.manifest.json'
            r1 = subprocess.run([sys.executable, str(SCRIPT), 'extract', str(src), '--output', str(compact)],
                                capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(r1.stdout)['paragraph_count'], 2)
            c_data = json.loads(compact.read_text(encoding='utf-8'))
            self.assertEqual(c_data, {'title': 'Hola', 'paragraphs': ['Uno <strong>dos</strong>.', 'Tres.']})

            tr = root / 'tr.json'
            tr.write_text(json.dumps({'title': 'Ahoj', 'paragraphs': ['Jeden <strong>dva</strong>.', 'Tři.']}),
                          encoding='utf-8')
            out = root / 'out.json'
            subprocess.run([sys.executable, str(SCRIPT), 'assemble', str(tr), '--source', str(src),
                            '--manifest', str(manifest), '--language', 'Czech', '--output', str(out)],
                           capture_output=True, text=True, check=True)
            res = json.loads(out.read_text(encoding='utf-8'))
            self.assertEqual(res['content'], '<p>Jeden <strong>dva</strong>.</p>\n<hr/>\n<p>Tři.</p>')
            self.assertEqual(res['review'], {'complete': False, 'language': 'Czech'})
            self.assertEqual(res['image_url'], 'https://example.com/a.jpg')

    def test_raw_content_waits_for_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source.json'
            source.write_text(json.dumps({'title': 'Story', 'content': 'First.\n\nSecond.', 'format': 'text'}))
            compact = root / 'compact.json'
            subprocess.run([sys.executable, str(SCRIPT), 'extract', str(source), '--output', str(compact)],
                           capture_output=True, text=True, check=True)
            translation = root / 'translation.json'
            translation.write_text(json.dumps({'title': 'Příběh', 'content': 'První.'}))
            out = root / 'out.json'
            subprocess.run([sys.executable, str(SCRIPT), 'assemble', str(translation), '--source', str(source),
                            '--manifest', str(root / 'compact.manifest.json'), '--language', 'Czech',
                            '--output', str(out)], capture_output=True, text=True, check=True)
            self.assertFalse(json.loads(out.read_text())['review']['complete'])

    def test_assemble_rejects_paragraph_count_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'source.json'
            src.write_text(json.dumps({
                'title': 'Hola',
                'content': '<p>Uno.</p><p>Dos.</p>',
                'format': 'html',
                'image_url': '',
                'source_url': 'https://example.com/post',
            }), encoding='utf-8')
            compact = root / 'compact.json'
            manifest = root / 'compact.manifest.json'
            subprocess.run([sys.executable, str(SCRIPT), 'extract', str(src), '--output', str(compact)],
                           capture_output=True, text=True, check=True)
            tr = root / 'tr.json'
            tr.write_text(json.dumps({'title': 'Ahoj', 'paragraphs': ['Jeden.']}), encoding='utf-8')
            out = root / 'out.json'
            r = subprocess.run([sys.executable, str(SCRIPT), 'assemble', str(tr), '--source', str(src),
                                '--manifest', str(manifest), '--language', 'Czech', '--output', str(out)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(json.loads(r.stdout)['ok'])

    def test_assemble_preserves_image_path_and_rejects_empty_paragraphs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'source.json'
            src.write_text(json.dumps({
                'title': 'Title',
                'content': 'First paragraph.\r\n\r\nSecond paragraph.',
                'format': 'text',
                'image_path': '/tmp/cover.jpg',
                'source_url': '',
            }), encoding='utf-8')
            compact = root / 'compact.json'
            manifest = root / 'compact.manifest.json'
            subprocess.run([sys.executable, str(SCRIPT), 'extract', str(src), '--output', str(compact)],
                           capture_output=True, text=True, check=True)
            tr = root / 'tr.json'
            tr.write_text(json.dumps({'title': 'Titul', 'paragraphs': ['První.', 'Druhý.']}), encoding='utf-8')
            out = root / 'out.json'
            subprocess.run([sys.executable, str(SCRIPT), 'assemble', str(tr), '--source', str(src),
                            '--manifest', str(manifest), '--language', 'Czech', '--output', str(out)],
                           capture_output=True, text=True, check=True)
            res = json.loads(out.read_text(encoding='utf-8'))
            self.assertEqual(res['image_path'], '/tmp/cover.jpg')
            self.assertNotIn('image_url', res)
            self.assertEqual(res['content'], 'První.\n\nDruhý.')

            bad_tr = root / 'bad.json'
            bad_tr.write_text(json.dumps({'title': 'Titul', 'paragraphs': ['První.', '   ']}), encoding='utf-8')
            bad_res = subprocess.run([sys.executable, str(SCRIPT), 'assemble', str(bad_tr), '--source', str(src),
                                      '--manifest', str(manifest), '--language', 'Czech', '--output', str(out)],
                                     capture_output=True, text=True)
            self.assertEqual(bad_res.returncode, 2)


if __name__ == '__main__':
    unittest.main()
