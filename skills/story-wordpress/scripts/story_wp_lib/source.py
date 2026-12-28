"""Extract structured WordPress data or a public HTML article."""
import html
import json
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment
import requests

from .config import validate_url, ConfigError


class SourceError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _public_url(value, base):
    try:
        return validate_url(urljoin(base, value)) if isinstance(value, str) and value.strip() else ''
    except ConfigError:
        return ''


def sanitize_html(content, base=''):
    soup = BeautifulSoup(content, 'html.parser')
    for node in soup.find_all(string=lambda text: isinstance(text, Comment)):
        node.extract()
    for node in soup.select('script,style,iframe,object,embed,form,input,button,nav,header,footer,aside,svg,template'):
        node.decompose()
    allowed = {'p','br','h1','h2','h3','h4','h5','h6','strong','em','b','i','u','s',
               'ul','ol','li','blockquote','pre','code','a','img','figure','figcaption','hr','table','thead','tbody','tr','th','td'}
    for node in list(soup.find_all(True)):
        if node.name not in allowed:
            node.unwrap()
            continue
        attrs = {}
        if node.name in ('a','img'):
            key = 'href' if node.name == 'a' else 'src'
            url = _public_url(node.get(key), base)
            if url:
                attrs[key] = url
            if node.name == 'img':
                if not url:
                    node.decompose()
                    continue
                attrs['alt'] = str(node.get('alt') or '')
        node.attrs = attrs
    return str(soup).strip()


def _wp_article(data, base):
    if not isinstance(data, dict):
        return None
    title_field, content_field = data.get('title'), data.get('content')
    if not isinstance(title_field, dict) or not isinstance(content_field, dict):
        return None
    title = BeautifulSoup(str(title_field.get('rendered') or ''), 'html.parser').get_text(' ', strip=True)
    content = sanitize_html(str(content_field.get('rendered') or ''), base)
    if not title or not BeautifulSoup(content, 'html.parser').get_text(strip=True):
        return None
    embedded = data.get('_embedded') or {}
    media = embedded.get('wp:featuredmedia', []) if isinstance(embedded, dict) else []
    first_media = media[0] if isinstance(media, list) and media and isinstance(media[0], dict) else {}
    image = _public_url(first_media.get('source_url'), base)
    if not image:
        node = BeautifulSoup(content, 'html.parser').find('img')
        image = node.get('src', '') if node else ''
    return dict(title=html.unescape(title), content=content, format='html', image_url=image, source_url=base)


def _jsonld_article(soup, base):
    """Extract fallback article from JSON-LD articleBody when HTML body is missing/truncated."""
    for script in soup.find_all('script', type='application/ld+json'):
        try:
            raw = json.loads(script.get_text() or '')
        except (ValueError, TypeError):
            continue
        candidates = []
        for entry in (raw if isinstance(raw, list) else [raw]):
            if isinstance(entry, dict):
                candidates.append(entry)
                if isinstance(entry.get('@graph'), list):
                    candidates.extend(g for g in entry['@graph'] if isinstance(g, dict))
        for item in candidates:
            body_text = item.get('articleBody')
            if not isinstance(body_text, str) or not body_text.strip():
                continue
            body_text = html.unescape(body_text).strip()
            all_p = [
                p.get_text(' ', strip=True)
                for p in soup.find_all('p')
                if not p.find_parent(['nav', 'header', 'footer', 'aside']) and p.get_text(' ', strip=True)
            ]
            prefix = body_text[:60].strip()
            start = next((i for i, text in enumerate(all_p) if prefix and prefix in text), None)
            if start is not None:
                paras = []
                for text in all_p[start:]:
                    if len(text) > 15 and text[:min(40, len(text))] not in body_text and paras:
                        break
                    paras.append(text)
                if len(' '.join(paras).split()) >= max(50, int(len(body_text.split()) * 0.85)):
                    content = '\n'.join(f'<p>{html.escape(p)}</p>' for p in paras)
                else:
                    content = '\n'.join(f'<p>{html.escape(line.strip())}</p>' for line in body_text.splitlines() if line.strip())
            else:
                content = '\n'.join(f'<p>{html.escape(line.strip())}</p>' for line in body_text.splitlines() if line.strip())
            title = html.unescape(str(item.get('headline') or '')).strip()
            img = item.get('image')
            first_img = img[0] if isinstance(img, list) and img else img
            raw_img = (
                first_img.get('url', '') if isinstance(first_img, dict)
                else (first_img if isinstance(first_img, str) else '')
            )
            return dict(title=title, content=content, image_url=_public_url(raw_img, base))
    return None


def fetch_article(url, session=None):
    validate_url(url)
    session = session or requests.Session()
    try:
        response = session.get(url, timeout=(10,45))
        response.raise_for_status()
        base = validate_url(response.url)
        if 'application/json' in response.headers.get('Content-Type', ''):
            article = _wp_article(response.json(), base)
            if article:
                return article
        soup = BeautifulSoup(response.content, 'html.parser')
        discovery = soup.select_one('link[rel="alternate"][type="application/json"][href]')
        if discovery:
            api_url = _public_url(discovery.get('href'), base)
            # Public discovery never receives credentials. Only follow same-origin REST discovery.
            if api_url and urlsplit(api_url).netloc.lower() == urlsplit(base).netloc.lower():
                try:
                    api = session.get(api_url, params={'_embed':'1'}, timeout=(10,45))
                    api.raise_for_status()
                    article = _wp_article(api.json(), base)
                    if article:
                        return article
                except (requests.RequestException, ValueError, TypeError):
                    pass
        article_context = soup.select_one('article')
        scope = article_context or soup
        # A selector list uses document order, so an outer <main> would win.
        # Prefer the dedicated body while retaining its article for the title.
        container = (scope.select_one('.entry-content') or scope.select_one('.post-content')
                     or article_context or soup.select_one('main'))
        heading = (article_context.find('h1') if article_context else None) or (container.find('h1') if container else None)
        fallback_heading = soup.find('h1')
        meta_title = soup.select_one('meta[property="og:title"]')
        meta_title_val = str(meta_title.get('content') or '').strip() if meta_title else ''
        title = (heading.get_text(' ', strip=True) if heading else
                 meta_title_val if meta_title_val else
                 fallback_heading.get_text(' ', strip=True) if fallback_heading else
                 soup.title.get_text(' ', strip=True) if soup.title else '')
        image_meta = soup.select_one('meta[property="og:image"]')
        image_meta_val = str(image_meta.get('content') or '').strip() if image_meta else ''
        image_node = container.find('img') if container else None
        image = _public_url(image_meta_val or (image_node.get('src') if image_node else ''), base)
        if container is not None and not container.select_one('input[type="password"]'):
            if heading and heading.parent is not None and heading in container.descendants:
                heading.extract()
            content = sanitize_html(str(container), base)
        else:
            content = ''
        body = BeautifulSoup(content, 'html.parser')
        html_words = len(body.get_text(' ', strip=True).split())
        if html_words < 200 and not (container and container.select_one('input[type="password"]')):
            ld = _jsonld_article(soup, base)
            if ld and len(BeautifulSoup(ld['content'], 'html.parser').get_text(' ', strip=True).split()) > html_words:
                title = title or ld['title']
                image = image or ld['image_url']
                content = ld['content']
                body = BeautifulSoup(content, 'html.parser')
        if not title or not body.select_one('p, li, blockquote') or not body.get_text(strip=True):
            raise SourceError('source_unavailable', 'No accessible article body; provide title and content directly.')
        return dict(title=title, content=content, format='html', image_url=image, source_url=base)
    except SourceError:
        raise
    except (requests.RequestException, ValueError, TypeError):
        raise SourceError('fetch_failed', 'Could not fetch an accessible article; provide title and content directly.') from None
