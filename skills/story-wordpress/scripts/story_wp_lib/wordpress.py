"""WordPress-only REST operations; never retries post creation."""
import html
import json
import mimetypes
from pathlib import Path
import re

import requests
from requests.auth import HTTPBasicAuth

from .config import ConfigError, validate_url
from .source import sanitize_html
from bs4 import BeautifulSoup


class WordPressError(Exception):
    def __init__(self, code, message, unknown=False):
        super().__init__(message)
        self.code = code
        self.unknown = unknown


def _article(article, pipeline, status):
    allowed = {'title','content','format','image_url','image_path','source_url','review'}
    if not isinstance(article, dict) or set(article)-allowed:
        raise ConfigError('invalid_article', 'Article must contain supported fields only.')
    if any(not isinstance(article.get(k), str) or not article[k].strip() for k in ('title','content')):
        raise ConfigError('invalid_article', 'Translated title and content are required.')
    review = article.get('review')
    if not isinstance(review, dict) or review.get('complete') is not True or review.get('language') != pipeline['language']:
        raise ConfigError('unreviewed_translation', 'Agent must review the complete translation in the pipeline language before publishing.')
    if status not in ('draft','publish'):
        raise ConfigError('invalid_status', 'status must be draft or publish.')
    category = pipeline.get('category_id')
    if category is not None and (type(category) is not int or category <= 0):
        raise ConfigError('invalid_category', 'category_id must be a positive integer or null.')
    if article.get('format') == 'text':
        paragraphs = re.split(r'\n[ \t]*\n', article['content'].replace('\r\n','\n').replace('\r','\n').strip())
        content = '\n'.join('<p>'+html.escape(p).replace('\n','<br>')+'</p>' for p in paragraphs if p.strip())
    elif article.get('format') == 'html':
        content = sanitize_html(article['content'], article.get('source_url') or '')
    else:
        raise ConfigError('invalid_format', 'format must be text or html.')
    if not BeautifulSoup(content, 'html.parser').get_text(strip=True):
        raise ConfigError('invalid_article', 'Translation has no publishable content.')
    if article.get('image_url') and article.get('image_path'):
        raise ConfigError('invalid_image', 'Use either image_url or image_path, not both.')
    for key in ('image_url','image_path','source_url'):
        if key in article and not isinstance(article[key], str):
            raise ConfigError('invalid_article', f'{key} must be text.')
    if article.get('image_url'):
        validate_url(article['image_url'])
    return content


class WordPressClient:
    def __init__(self, account, password, session=None):
        self.base = validate_url(account['url'], site=True) + '/wp-json/wp/v2/'
        self.auth = HTTPBasicAuth(account['username'], password)
        self.session = session or requests.Session()

    def _get(self, endpoint, params):
        try:
            response = self.session.get(self.base+endpoint, auth=self.auth, params=params,
                                        timeout=(10,45), allow_redirects=False)
            if not 200 <= response.status_code < 300:
                raise WordPressError('wordpress_rejected', f'WordPress read failed (HTTP {response.status_code}); check URL and account permissions.')
            return response, response.json()
        except (requests.RequestException, ValueError):
            raise WordPressError('wordpress_read_failed', 'Could not read a valid WordPress response; check the account and connection.') from None

    def check_account(self):
        _, user = self._get('users/me', {'context':'edit'})
        if not isinstance(user, dict) or type(user.get('id')) is not int or user['id'] <= 0:
            raise WordPressError('wordpress_read_failed', 'WordPress did not return an authenticated user.')
        return {'id':user['id'], 'name':str(user.get('name') or ''), 'authenticated':True}

    def categories(self):
        page, total, result = 1, 1, []
        while page <= total:
            response, items = self._get('categories', {'per_page':100, 'page':page, 'hide_empty':'false'})
            if not isinstance(items, list) or any(not isinstance(x, dict) or type(x.get('id')) is not int or not isinstance(x.get('name'),str) for x in items):
                raise WordPressError('wordpress_read_failed', 'WordPress returned invalid categories.')
            result.extend({'id':x['id'], 'name':x['name']} for x in items)
            try:
                total = int(response.headers.get('X-WP-TotalPages', '1'))
                if total < 0 or total > 1000:
                    raise ValueError
            except ValueError:
                raise WordPressError('wordpress_read_failed', 'WordPress returned invalid category pagination.') from None
            page += 1
        return result

    def _upload(self, article):
        limit = 20*1024*1024
        if article.get('image_path'):
            path = Path(article['image_path'])
            if path.stat().st_size > limit:
                raise ValueError('Image too large')
            content = path.read_bytes()
            mime = mimetypes.guess_type(path.name)[0]
        else:
            # Deliberately not self.session: never carry WP auth to source/image hosts.
            response = requests.get(article['image_url'], timeout=(10,45), stream=True)
            try:
                response.raise_for_status()
                mime = response.headers.get('Content-Type','').split(';',1)[0].lower().strip()
                chunks, size = [], 0
                for chunk in response.iter_content(64*1024):
                    size += len(chunk)
                    if size > limit:
                        raise ValueError('Image too large')
                    chunks.append(chunk)
                content = b''.join(chunks)
            finally:
                response.close()
        extensions = {'image/jpeg':'jpg','image/png':'png','image/gif':'gif','image/webp':'webp'}
        if mime not in extensions or not content:
            raise ValueError('Unsupported or empty image')
        filename = 'story-image.'+extensions[mime]
        response = self.session.post(self.base+'media', auth=self.auth, data=content,
            headers={'Content-Type':mime,'Content-Disposition':f'attachment; filename="{filename}"'},
            timeout=(10,60), allow_redirects=False)
        if not 200 <= response.status_code < 300:
            raise WordPressError('media_failed','WordPress rejected the image.')
        data = response.json()
        if not isinstance(data,dict) or type(data.get('id')) is not int or data['id'] <= 0:
            raise ValueError('Invalid media response')
        return data['id']

    def publish(self, article, pipeline, status=None):
        status = status or pipeline['status']
        content = _article(article, pipeline, status)
        payload = {'title':article['title'].strip(), 'content':content, 'status':status}
        if pipeline.get('category_id') is not None:
            payload['categories'] = [pipeline['category_id']]
        warnings = []
        if article.get('image_url') or article.get('image_path'):
            try:
                payload['featured_media'] = self._upload(article)
            except (requests.RequestException, OSError, ValueError, WordPressError):
                warnings.append('Featured image could not be uploaded; the post was created without it.')
        try:
            response = self.session.post(self.base+'posts', auth=self.auth, json=payload,
                                         timeout=(10,60), allow_redirects=False)
        except requests.RequestException:
            raise WordPressError('publish_unknown', 'WordPress may have created the post. Check the site before publishing again; this request was not retried.', unknown=True) from None
        if not 200 <= response.status_code < 300:
            unknown = response.status_code >= 500 or response.status_code == 408
            message = ('WordPress may have created the post. Check the site before publishing again; this request was not retried.' if unknown else
                       f'WordPress rejected post creation (HTTP {response.status_code}); check URL, category and account permissions.')
            raise WordPressError('publish_unknown' if unknown else 'publish_rejected', message, unknown)
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict) or type(data.get('id')) is not int or data['id'] <= 0:
            raise WordPressError('publish_unknown', 'WordPress returned no valid post ID. Check the site before publishing again; this request was not retried.', True)
        link = data.get('link')
        try:
            link = validate_url(link)
        except ConfigError:
            link = None
            warnings.append('The post ID is known but its link is unavailable; inspect this post ID in WordPress. Do not create it again.')
        actual_status = data.get('status')
        if actual_status not in ('publish','draft','pending','future','private'):
            actual_status = 'unknown'
            warnings.append('The post ID is known but WordPress did not confirm its status; inspect it before posting again.')
        elif actual_status != status:
            warnings.append('WordPress returned a different post status than requested; inspect the existing post.')
        return {'post_id':data['id'], 'url':link, 'status':actual_status, 'warnings':warnings}
