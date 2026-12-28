import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import requests
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from story_wp_lib.source import fetch_article, SourceError, sanitize_html

FIXTURES = Path(__file__).parent/'fixtures'


def response(text, url='https://source.test/story', status=200, kind='text/html'):
    result = requests.Response()
    result.status_code = status
    result.url = url
    result._content = text.encode('utf-8')
    result.encoding = 'utf-8'
    result.headers['Content-Type'] = kind
    return result


class SourceTests(unittest.TestCase):
    def test_nested_main_uses_article_body_and_its_title(self):
        session = Mock()
        session.get.return_value = response('''<main>
          <section><h1>Daily Stories</h1><p>Subscribe to our newsletter.</p></section>
          <article><header><h1>The requested story</h1></header>
            <div class="entry-content"><p>First paragraph.</p><p>The ending.</p></div>
            <section><h2>Read next</h2><p>A different story teaser.</p></section>
          </article></main>''')
        article = fetch_article('https://source.test/story', session)
        self.assertEqual(article['title'], 'The requested story')
        self.assertIn('<p>First paragraph.</p>', article['content'])
        self.assertIn('<p>The ending.</p>', article['content'])
        for unwanted in ['Daily Stories','newsletter','Read next','different story teaser']:
            self.assertNotIn(unwanted, article['content'])

    def test_html_fallback_preserves_structure_and_image(self):
        session = Mock()
        session.get.return_value = response((FIXTURES/'article.html').read_text())
        article = fetch_article('https://source.test/story', session)
        self.assertEqual(article['title'], 'A story')
        self.assertIn('<p>First paragraph.</p>', article['content'])
        self.assertIn('<p>Second paragraph.</p>', article['content'])
        self.assertIn('<li>Detail</li>', article['content'])
        self.assertNotIn('Ignore menu', article['content'])
        self.assertNotIn('ignore()', article['content'])
        self.assertEqual(article['image_url'], 'https://source.test/cover.jpg')
        self.assertNotIn('review', article)

    def test_wordpress_discovery_preserves_subdirectory(self):
        page = '<link rel="alternate" type="application/json" href="/blog/wp-json/wp/v2/posts/42"><article><h1>Fallback</h1><p>Fallback body.</p></article>'
        session = Mock()
        session.get.side_effect = [response(page), response((FIXTURES/'wp_post.json').read_text(), kind='application/json')]
        article = fetch_article('https://source.test/blog/story', session)
        self.assertEqual(article['title'], 'WP & Story')
        self.assertIn('<p>Second paragraph.</p>', article['content'])
        self.assertEqual(article['image_url'], 'https://source.test/wp-cover.jpg')
        self.assertEqual(session.get.call_args_list[1].args[0], 'https://source.test/blog/wp-json/wp/v2/posts/42')

    def test_api_failure_and_malformed_json_fall_back(self):
        page = '<link rel="alternate" type="application/json" href="/wp-json/wp/v2/posts/42">' + (FIXTURES/'article.html').read_text()
        for failure in [response('Forbidden', status=403), response('not JSON', kind='application/json')]:
            session = Mock()
            session.get.side_effect = [response(page), failure]
            self.assertEqual(fetch_article('https://source.test/story', session)['title'], 'A story')

    def test_no_image_is_allowed(self):
        session = Mock()
        session.get.return_value = response('<article><h1>Story</h1><p>The entire story.</p></article>')
        self.assertEqual(fetch_article('https://source.test/story', session)['image_url'], '')

    def test_http_errors_login_and_empty_pages_stop(self):
        for page in [response('Denied', status=403), response('<main><h1>Sign in</h1><form><input type="password"></form></main>'), response('<html><title>Empty</title><nav>menu</nav></html>')]:
            session = Mock()
            session.get.return_value = page
            with self.assertRaises(SourceError):
                fetch_article('https://source.test/story', session)

    def test_transport_error_is_sanitized(self):
        session = Mock()
        session.get.side_effect = requests.Timeout('secret-value')
        with self.assertRaises(SourceError) as caught:
            fetch_article('https://source.test/story', session)
        self.assertNotIn('secret-value', str(caught.exception))

    def test_sanitizer_preserves_text_but_drops_executable_markup(self):
        cleaned = sanitize_html('<p onclick="bad()">Hello <strong>world</strong><a href="javascript:bad()">link</a></p><iframe>evil</iframe><script>bad()</script>', 'https://source.test')
        self.assertIn('Hello <strong>world</strong>', cleaned)
        for bad in ['onclick', 'javascript:', '<iframe', '<script', 'bad()']:
            self.assertNotIn(bad, cleaned)

    def test_jsonld_articlebody_fallback_used_when_article_tag_is_short_teaser(self):
        long_p1 = 'Opening paragraph of the real story ' + 'word ' * 60
        long_p2 = 'Second paragraph with the full ending ' + 'detail ' * 50
        ld_json = f'{{"@type":"NewsArticle","headline":"Real Title","articleBody":"{long_p1}\\n{long_p2}"}}'
        page_html = f'''<html><head><title>Real Title</title>
            <meta property="og:image" content="https://source.test/cover.jpg"/>
            <script type="application/ld+json">{ld_json}</script></head>
            <body><article><p>Short related teaser only.</p></article>
            <div><p>{long_p1}</p><p>{long_p2}</p><p>Related unrelated footer card.</p></div></body></html>'''
        session = Mock()
        session.get.return_value = response(page_html)
        article = fetch_article('https://source.test/story', session)
        self.assertIn('Opening paragraph of the real story', article['content'])
        self.assertIn('Second paragraph with the full ending', article['content'])
        self.assertNotIn('Related unrelated footer card', article['content'])
        self.assertEqual(article['image_url'], 'https://source.test/cover.jpg')

    def test_jsonld_graph_and_utf8_without_charset(self):
        long_body = 'Příběh začíná zde.\n' + ('Další věta v češtině. ' * 25)
        ld_json = json.dumps({
            '@context': 'https://schema.org',
            '@graph': [{
                '@type': 'Article',
                'headline': 'Příběh dne',
                'articleBody': long_body,
                'image': [{'url': 'https://source.test/graph.jpg'}],
            }],
        })
        page_bytes = (
            f'<html><head><title>Příběh</title>'
            f'<script type="application/ld+json">{ld_json}</script></head>'
            f'<body><article><p>Teaser.</p></article></body></html>'
        ).encode('utf-8')
        resp = response('')
        resp._content = page_bytes
        resp.headers = {'Content-Type': 'text/html'}
        session = Mock()
        session.get.return_value = resp
        article = fetch_article('https://source.test/graph-story', session)
        self.assertEqual(article['title'], 'Příběh')
        self.assertEqual(article['image_url'], 'https://source.test/graph.jpg')
        self.assertIn('Příběh začíná zde.', article['content'])


if __name__ == '__main__':
    unittest.main()
