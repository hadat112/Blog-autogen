"""Transport tests cover scripts; host model choices require behavioral walkthroughs.

Walkthroughs: missing config -> setup -> continue original request; manual Czech
text -> no fetch; selectable model -> delegate only source/prompt/language;
no selectable model -> current agent translates without an API account.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import story_wp


def reply(data, status=200):
    result = requests.Response()
    result.status_code = status
    result.url = 'https://source.test/story'
    result.encoding = 'utf-8'
    result._content = (data if isinstance(data,str) else json.dumps(data)).encode('utf-8')
    return result


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = patch.dict(os.environ, {'STORY_WORDPRESS_CONFIG_DIR':str(self.root/'config')})
        env.start()
        self.addCleanup(env.stop)

    def invoke(self, args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = story_wp.main(args)
        return code,json.loads(output.getvalue())

    def file(self, name, data):
        path = self.root/name
        path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        return str(path)

    def seed(self):
        account = self.file('account.json', dict(id='wp',name='WP',url='https://example.org',username='editor',application_password='secret-value\nčeský'))
        self.assertEqual(self.invoke(['account','save','--input',account])[0],0)
        pipeline = self.file('pipeline.json', dict(id='cz',name='Czech stories',aliases=['Séc'],account_id='wp',language='Czech',status='publish',category_id=7))
        self.assertEqual(self.invoke(['pipeline','save','--input',pipeline])[0],0)

    def translated(self, **changes):
        article = dict(title='Název',content='První odstavec.\n\nDruhý odstavec.',format='text',image_url='',review={'complete':True,'language':'Czech'})
        article.update(changes)
        return self.file('translated.json',article)

    def test_relocated_bundle_bootstraps_from_other_directory(self):
        installed = self.root/'installed'/'story-wordpress'
        shutil.copytree(ROOT,installed,ignore=shutil.ignore_patterns('.venv','__pycache__','*.pyc'))
        env = dict(os.environ,STORY_WORDPRESS_CONFIG_DIR=str(self.root/'isolated-config'))
        env.pop('PYTHONPATH',None)
        command = [sys.executable,str(installed/'scripts'/'story_wp.py')]
        listed = subprocess.run(command+['pipeline','list'],cwd=self.root,env=env,capture_output=True,text=True)
        self.assertEqual(listed.returncode,0,listed.stderr)
        self.assertEqual(json.loads(listed.stdout)['data'],[])
        self.assertFalse((self.root/'isolated-config').exists())
        account = self.file('account.json',dict(id='wp',name='WP',url='https://example.org',username='u',application_password='secret-value'))
        saved = subprocess.run(command+['account','save','--input',account],cwd=self.root,env=env,capture_output=True,text=True)
        self.assertEqual(saved.returncode,0,saved.stderr)
        self.assertNotIn('secret-value',saved.stdout+saved.stderr)
        pipeline = self.file('pipeline.json',dict(id='cz',name='Czech stories',aliases=['Séc'],account_id='wp',language='Czech',status='publish'))
        saved = subprocess.run(command+['pipeline','save','--input',pipeline],cwd=self.root,env=env,capture_output=True,text=True)
        self.assertEqual(saved.returncode,0,saved.stderr)
        resolved = subprocess.run(command+['resolve','Séc'],cwd=self.root,env=env,capture_output=True,text=True)
        self.assertEqual(json.loads(resolved.stdout)['data']['id'],'cz')
        self.assertEqual(sorted(p.name for p in (self.root/'isolated-config').iterdir()),['config.json','secrets.json'])

    def test_manual_publish_uses_pipeline_and_never_fetches(self):
        self.seed()
        session = Mock()
        session.post.return_value = reply({'id':42,'link':'https://example.org/story','status':'publish'})
        with patch('story_wp_lib.wordpress.requests.Session',return_value=session):
            code,result = self.invoke(['publish','Séc','--input',self.translated()])
        self.assertEqual(code,0)
        self.assertEqual(result['data']['url'],'https://example.org/story')
        self.assertIn('<p>První odstavec.</p>\n<p>Druhý odstavec.</p>',session.post.call_args.kwargs['json']['content'])
        session.get.assert_not_called()
        self.assertEqual(sorted(p.name for p in (self.root/'config').iterdir()),['config.json','secrets.json'])

    def test_url_fetch_then_agent_translation_then_publish(self):
        self.seed()
        session = Mock()
        session.get.return_value = reply('<article><h1>Source</h1><p>First paragraph.</p><p>Second paragraph.</p></article>')
        session.post.return_value = reply({'id':42,'link':'https://example.org/story','status':'publish'})
        destination = self.root/'source.json'
        with patch('story_wp_lib.source.requests.Session',return_value=session):
            code,result = self.invoke(['fetch','https://source.test/story','--output',str(destination)])
            self.assertEqual(code,0)
            source = json.loads(destination.read_text())
            self.assertEqual(source['title'],'Source')
            self.assertNotIn('review',source)
            # The host, not a provider script, supplies the reviewed translation.
            code,result = self.invoke(['publish','cz','--input',self.translated()])
        self.assertEqual(code,0)
        self.assertEqual(result['data']['post_id'],42)
        self.assertEqual(session.get.call_args.args[0],'https://source.test/story')
        self.assertEqual(session.post.call_args.args[0],'https://example.org/wp-json/wp/v2/posts')

    def test_ambiguous_selector_causes_no_network(self):
        self.seed()
        other = self.file('other.json',dict(id='cz2',name='Second',aliases=['second'],account_id='wp',language='Czech'))
        self.invoke(['pipeline','save','--input',other])
        with patch('requests.Session') as network:
            code,result = self.invoke(['publish','Czech','--input',self.translated()])
        self.assertEqual(code,2)
        self.assertEqual(result['error']['code'],'ambiguous_pipeline')
        self.assertEqual(len(result['candidates']),2)
        network.assert_not_called()

    def test_invalid_translation_does_not_send_http(self):
        self.seed()
        session = Mock()
        with patch('story_wp_lib.wordpress.requests.Session',return_value=session):
            code,result = self.invoke(['publish','cz','--input',self.translated(review={})])
        self.assertEqual(code,2)
        self.assertEqual(result['error']['code'],'unreviewed_translation')
        self.assertEqual(session.mock_calls,[])

    def test_unknown_publication_returns_exit_four_without_retry(self):
        self.seed()
        session = Mock()
        session.post.side_effect = requests.Timeout('secret-value')
        with patch('story_wp_lib.wordpress.requests.Session',return_value=session):
            code,result = self.invoke(['publish','cz','--input',self.translated()])
        self.assertEqual(code,4)
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['code'],'publish_unknown')
        self.assertNotIn('secret-value',json.dumps(result))
        self.assertEqual(session.post.call_count,1)

    def test_fetch_failure_has_no_output_file_or_publication(self):
        output = self.root/'failed-source.json'
        session = Mock()
        session.get.side_effect = requests.Timeout('secret-value')
        with patch('story_wp_lib.source.requests.Session',return_value=session):
            code,result = self.invoke(['fetch','https://source.test/story','--output',str(output)])
        self.assertEqual(code,3)
        self.assertFalse(output.exists())
        session.post.assert_not_called()
        self.assertNotIn('secret-value',json.dumps(result))

    def test_bad_json_and_unknown_arguments_return_json(self):
        path = self.root/'invalid.json'
        path.write_text('{')
        for args in [['account','save','--input',str(path)],['unknown'],['account','save','--password','secret-value']]:
            code,result = self.invoke(args)
            self.assertEqual(code,2)
            self.assertFalse(result['ok'])
            self.assertNotIn('secret-value',json.dumps(result))

    def test_doctor_does_not_claim_ready_when_dependency_missing(self):
        with patch('story_wp.importlib.util.find_spec',side_effect=lambda name: None if name=='bs4' else object()):
            code,result = self.invoke(['doctor'])
        self.assertEqual(code,0)
        self.assertFalse(result['data']['ready'])
        self.assertEqual(result['data']['missing'],['bs4'])


if __name__ == '__main__':
    unittest.main()
