import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import requests
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from story_wp_lib.wordpress import WordPressClient, WordPressError
from story_wp_lib.config import ConfigError


def reply(data, status=200, headers=None):
    r = requests.Response()
    r.status_code = status
    r.url = 'https://example.org/blog/wp-json/wp/v2/posts'
    r._content = json.dumps(data).encode()
    r.headers.update(headers or {})
    return r


class WordPressTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.client = WordPressClient(dict(url='https://example.org/blog', username='u'), 'secret-value', self.session)
        self.pipeline = dict(language='Czech', status='publish', category_id=7)
        self.article = dict(title='Název', content='První & odstavec.\n\nDruhý odstavec.', format='text', image_url='', review=dict(complete=True, language='Czech'))
        self.session.post.return_value = reply(dict(id=42, link='https://example.org/blog/story', status='publish'))

    def test_text_is_escaped_and_category_and_subpath_are_preserved(self):
        result = self.client.publish(self.article, self.pipeline)
        args, kwargs = self.session.post.call_args
        self.assertEqual(args[0], 'https://example.org/blog/wp-json/wp/v2/posts')
        self.assertEqual(kwargs['json']['content'], '<p>První &amp; odstavec.</p>\n<p>Druhý odstavec.</p>')
        self.assertEqual(kwargs['json']['categories'], [7])
        self.assertFalse(kwargs['allow_redirects'])
        self.assertEqual(result['post_id'], 42)

    def test_override_does_not_change_pipeline(self):
        self.client.publish(self.article, self.pipeline, status='draft')
        self.assertEqual(self.session.post.call_args.kwargs['json']['status'], 'draft')
        self.assertEqual(self.pipeline['status'], 'publish')

    def test_html_is_sanitized(self):
        self.client.publish(dict(self.article, format='html', content='<p onclick="x()">Dobrý <strong>den</strong>.</p><script>bad()</script>'), self.pipeline)
        self.assertEqual(self.session.post.call_args.kwargs['json']['content'], '<p>Dobrý <strong>den</strong>.</p>')

    def test_invalid_translation_prevents_all_network_requests(self):
        for changes in [dict(title=' '), dict(content=' '), dict(content='<script>only()</script>',format='html'),
                        dict(review={}), dict(review={'complete':False,'language':'Czech'}),
                        dict(review={'complete':True,'language':'Polish'}), dict(unrecognized='x')]:
            with self.subTest(changes=changes), self.assertRaises(ConfigError):
                self.client.publish(dict(self.article, **changes), self.pipeline)
        self.assertEqual(self.session.mock_calls, [])

    def test_timeout_is_unknown_and_never_retried(self):
        self.session.post.side_effect = requests.Timeout('secret-value')
        with self.assertRaises(WordPressError) as caught:
            self.client.publish(self.article, self.pipeline)
        self.assertTrue(caught.exception.unknown)
        self.assertEqual(self.session.post.call_count, 1)
        self.assertNotIn('secret-value', str(caught.exception))

    def test_rejection_vs_uncertain_server_response(self):
        for status in [400,401,403,429,500,502,408,302]:
            with self.subTest(status=status):
                self.session.post.return_value = reply({'message':'secret-value'}, status)
                with self.assertRaises(WordPressError) as caught:
                    self.client.publish(self.article, self.pipeline)
                self.assertEqual(caught.exception.unknown, status >= 500 or status == 408)
                self.assertNotIn('secret-value', str(caught.exception))

    def test_non_json_success_is_unknown(self):
        self.session.post.return_value = reply(None)
        self.session.post.return_value._content = b'proxy garbage secret-value'
        with self.assertRaises(WordPressError) as caught:
            self.client.publish(self.article, self.pipeline)
        self.assertTrue(caught.exception.unknown)
        self.assertEqual(self.session.post.call_count, 1)

    def test_known_post_id_is_returned_when_link_is_missing(self):
        self.session.post.return_value = reply({'id':42, 'status':'publish'})
        result = self.client.publish(self.article, self.pipeline)
        self.assertEqual(result['post_id'], 42)
        self.assertTrue(result['warnings'])
        self.assertEqual(self.session.post.call_count, 1)

    def test_categories_are_paginated_and_account_check_is_authenticated(self):
        self.session.get.side_effect = [reply([{'id':1,'name':'One'}],headers={'X-WP-TotalPages':'2'}), reply([{'id':7,'name':'Stories'}])]
        self.assertEqual(self.client.categories(), [{'id':1,'name':'One'},{'id':7,'name':'Stories'}])
        self.assertEqual(self.session.get.call_args.kwargs['params']['page'], 2)
        self.session.get.side_effect = None
        self.session.get.return_value = reply({'id':5,'name':'Editor','capabilities':{'edit_posts':True}})
        self.assertEqual(self.client.check_account()['id'], 5)
        self.assertIn('auth', self.session.get.call_args.kwargs)

    def test_media_upload_uses_actual_mime_and_separate_download(self):
        image = Mock()
        image.status_code = 200
        image.headers = {'Content-Type':'image/jpeg'}
        image.iter_content.return_value = iter([b'jpeg bytes'])
        self.session.post.side_effect = [reply({'id':90}), reply({'id':42,'link':'https://example.org/blog/story','status':'publish'})]
        with patch('story_wp_lib.wordpress.requests.get', return_value=image) as download:
            result = self.client.publish(dict(self.article,image_url='https://source.test/photo.jpg'), self.pipeline)
        self.assertNotIn('auth', download.call_args.kwargs)
        media = self.session.post.call_args_list[0]
        self.assertEqual(media.kwargs['headers']['Content-Type'], 'image/jpeg')
        self.assertEqual(self.session.post.call_args_list[1].kwargs['json']['featured_media'],90)
        self.assertEqual(result['warnings'], [])

    def test_media_failure_is_a_warning_and_post_still_created(self):
        with patch('story_wp_lib.wordpress.requests.get', side_effect=requests.Timeout('secret-value')):
            result = self.client.publish(dict(self.article,image_url='https://source.test/photo.jpg'), self.pipeline)
        self.assertEqual(result['post_id'],42)
        self.assertTrue(result['warnings'])
        self.assertNotIn('secret-value', str(result))

    def test_timeout_after_media_does_not_repeat_post_creation(self):
        image = Mock(status_code=200, headers={'Content-Type':'image/png'})
        image.iter_content.return_value = iter([b'image'])
        self.session.post.side_effect = [reply({'id':90}), requests.ConnectionError('secret-value')]
        with patch('story_wp_lib.wordpress.requests.get', return_value=image), self.assertRaises(WordPressError) as caught:
            self.client.publish(dict(self.article,image_url='https://source.test/image.png'), self.pipeline)
        self.assertTrue(caught.exception.unknown)
        self.assertEqual(self.session.post.call_count,2)


if __name__ == '__main__':
    unittest.main()
