import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from story_wp_lib.config import (ConfigError, config_dir, load_config, save_account,
    save_pipeline, resolve_pipeline, delete_record, get_account)
import story_wp


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'config'
        self.account = dict(id='wp', name='WP', url='https://example.org/blog/',
                            username='editor', application_password='secret-value')
        self.pipeline = dict(id='cz', name='Czech stories', aliases=['Séc'],
            account_id='wp', language='Czech', prompt='Translate fully', category_id=7, status='publish')

    def seed(self):
        save_account(self.root, self.account)
        save_pipeline(self.root, self.pipeline)

    def test_read_empty_does_not_create_directory(self):
        self.assertEqual(load_config(self.root)['pipelines'], [])
        self.assertFalse(self.root.exists())

    def test_alias_resolves_without_secret(self):
        self.seed()
        resolved = resolve_pipeline(self.root, '  SÉC  ')
        self.assertEqual(resolved['id'], 'cz')
        self.assertNotIn('secret-value', json.dumps(resolved))
        self.assertNotIn('secret-value', (self.root/'config.json').read_text())
        self.assertEqual(get_account(self.root, 'wp')[1], 'secret-value')
        self.assertEqual(get_account(self.root, 'wp')[0]['url'], 'https://example.org/blog')

    def test_two_language_matches_are_ambiguous(self):
        self.seed()
        save_pipeline(self.root, dict(self.pipeline, id='cz2', name='Second', aliases=['other']))
        with self.assertRaises(ConfigError) as caught:
            resolve_pipeline(self.root, 'Czech')
        self.assertEqual(caught.exception.code, 'ambiguous_pipeline')
        self.assertEqual(len(caught.exception.candidates), 2)

    def test_name_alias_and_id_collisions_are_rejected(self):
        self.seed()
        for value in ['sÉc', 'czech stories', 'cz']:
            with self.subTest(value=value), self.assertRaises(ConfigError):
                save_pipeline(self.root, dict(self.pipeline, id='cz2', name='Second', aliases=[value]))

    def test_references_and_fields_are_validated(self):
        save_account(self.root, self.account)
        for changes in [dict(account_id='missing'), dict(category_id=True), dict(category_id=0),
                        dict(status='private'), dict(concurrency=2), dict(language=' '), dict(aliases='Séc')]:
            with self.subTest(changes=changes), self.assertRaises(ConfigError):
                save_pipeline(self.root, dict(self.pipeline, **changes))
        for url in ['no-url', 'https://user:pass@example.org', 'https://example.org/?x=1']:
            with self.subTest(url=url), self.assertRaises(ConfigError):
                save_account(self.root, dict(self.account, url=url))

    def test_account_update_retains_or_replaces_secret(self):
        self.seed()
        public = dict(get_account(self.root, 'wp')[0], name='New')
        public.pop('secret_ref')
        save_account(self.root, public)
        self.assertEqual(get_account(self.root, 'wp')[1], 'secret-value')
        save_account(self.root, dict(public, application_password='replacement'))
        self.assertEqual(get_account(self.root, 'wp')[1], 'replacement')

    def test_referenced_account_cannot_be_deleted(self):
        self.seed()
        with self.assertRaises(ConfigError):
            delete_record(self.root, 'account', 'wp')
        delete_record(self.root, 'pipeline', 'cz')
        delete_record(self.root, 'account', 'wp')
        self.assertEqual(load_config(self.root)['accounts'], [])
        self.assertNotIn('wp', json.loads((self.root/'secrets.json').read_text()))

    def test_atomic_failure_keeps_previous_config(self):
        self.seed()
        before = (self.root/'config.json').read_bytes()
        with patch('story_wp_lib.config.os.replace', side_effect=OSError('disk')), self.assertRaises(ConfigError):
            save_pipeline(self.root, dict(self.pipeline, name='Updated'))
        self.assertEqual((self.root/'config.json').read_bytes(), before)

    def test_secret_permissions_and_default_prompt(self):
        save_account(self.root, self.account)
        payload = dict(self.pipeline)
        payload.pop('prompt')
        result = save_pipeline(self.root, payload)
        self.assertIn('Translate', result['prompt'])
        if os.name == 'posix':
            self.assertEqual((self.root/'secrets.json').stat().st_mode & 0o777, 0o600)

    def test_corrupt_or_unknown_config_does_not_reset(self):
        self.root.mkdir()
        for content in ['{', '{"version":9,"accounts":[],"pipelines":[]}']:
            (self.root/'config.json').write_text(content)
            with self.assertRaises(ConfigError):
                load_config(self.root)

    def test_cli_never_echoes_password(self):
        input_path = Path(self.tmp.name)/'input.json'
        input_path.write_text(json.dumps(self.account))
        out = io.StringIO()
        with patch.dict(os.environ, {'STORY_WORDPRESS_CONFIG_DIR':str(self.root)}), contextlib.redirect_stdout(out):
            code = story_wp.main(['account', 'save', '--input', str(input_path)])
        self.assertEqual(code, 0)
        self.assertNotIn('secret-value', out.getvalue())
        self.assertEqual(json.loads(out.getvalue())['data']['id'], 'wp')


if __name__ == '__main__':
    unittest.main()
