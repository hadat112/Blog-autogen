"""User-owned account and pipeline JSON, independent of the skill installation."""
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit


class ConfigError(Exception):
    def __init__(self, code, message, candidates=None):
        super().__init__(message)
        self.code = code
        self.candidates = candidates


def config_dir():
    return Path(os.environ.get('STORY_WORDPRESS_CONFIG_DIR') or Path.home()/'.config'/'story-wordpress').expanduser()


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default
    except (OSError, ValueError, UnicodeError):
        raise ConfigError('invalid_config', 'Cannot read valid configuration JSON.') from None


def _atomic(path, data):
    name = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            name = stream.name
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    except OSError:
        raise ConfigError('config_write_failed', 'Could not write configuration; previous file was preserved.') from None
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ConfigError('invalid_input', f'{field} must be nonempty text.')
    return value.strip()


def normalize(value):
    return ' '.join(value.split()).casefold()


def validate_url(value, *, site=False):
    value = _text(value, 'url')
    try:
        parts = urlsplit(value)
        valid = (parts.scheme in ('http', 'https') and parts.hostname and
                 not parts.username and not parts.password and not any(c.isspace() for c in value))
        _ = parts.port
        if site:
            valid = valid and not parts.query and not parts.fragment
        if not valid:
            raise ValueError
    except ValueError:
        raise ConfigError('invalid_url', 'Use an absolute HTTP(S) URL without embedded credentials.') from None
    return value.rstrip('/') if site else value


def _keys(payload, allowed):
    if not isinstance(payload, dict) or set(payload) - set(allowed):
        raise ConfigError('invalid_input', 'Input must be an object containing supported fields only.')


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}', value):
        raise ConfigError('invalid_id', 'ID must contain 1–64 letters, numbers, underscores or hyphens.')
    return value


def _account(payload, stored=False):
    allowed = {'id', 'name', 'url', 'username', 'secret_ref'} if stored else {'id', 'name', 'url', 'username', 'application_password'}
    _keys(payload, allowed)
    record = {'id':_id(payload.get('id')), 'name':_text(payload.get('name'), 'name'),
              'url':validate_url(payload.get('url'), site=True), 'username':_text(payload.get('username'), 'username')}
    record['secret_ref'] = record['id']
    if stored and payload.get('secret_ref') != record['id']:
        raise ConfigError('invalid_config', 'Account secret reference must match account ID.')
    return record


def _pipeline(payload):
    _keys(payload, {'id','name','aliases','account_id','language','prompt','category_id','status'})
    record = {k:_text(payload.get(k), k) for k in ('id','name','account_id','language')}
    record['id'] = _id(record['id'])
    aliases = payload.get('aliases', [])
    if not isinstance(aliases, list):
        raise ConfigError('invalid_input', 'aliases must be a list of names.')
    record['aliases'] = [_text(alias, 'alias') for alias in aliases]
    default = Path(__file__).resolve().parents[2]/'references'/'default-prompt.txt'
    record['prompt'] = _text(payload['prompt'] if 'prompt' in payload else default.read_text(encoding='utf-8'), 'prompt')
    record['category_id'] = payload.get('category_id')
    if record['category_id'] is not None and (type(record['category_id']) is not int or record['category_id'] <= 0):
        raise ConfigError('invalid_input', 'category_id must be a positive integer or null.')
    record['status'] = payload.get('status', 'publish')
    if record['status'] not in ('publish', 'draft'):
        raise ConfigError('invalid_input', 'status must be publish or draft.')
    return record


def _validate(config):
    if not isinstance(config, dict) or set(config) != {'version','accounts','pipelines'} or type(config['version']) is not int or config['version'] != 1:
        raise ConfigError('invalid_config', 'Configuration must use version 1.')
    if not isinstance(config['accounts'], list) or not isinstance(config['pipelines'], list):
        raise ConfigError('invalid_config', 'accounts and pipelines must be lists.')
    accounts = [_account(item, stored=True) for item in config['accounts']]
    if len({item['id'] for item in accounts}) != len(accounts):
        raise ConfigError('duplicate_id', 'Account IDs must be unique.')
    pipelines = [_pipeline(item) for item in config['pipelines']]
    tokens = {}
    for pipeline in pipelines:
        if pipeline['account_id'] not in {item['id'] for item in accounts}:
            raise ConfigError('missing_account', 'Pipeline references an unknown WordPress account.')
        for token in [pipeline['id'], pipeline['name'], *pipeline['aliases']]:
            key = normalize(token)
            if key in tokens and tokens[key] is not pipeline:
                raise ConfigError('duplicate_alias', 'Pipeline IDs, names and aliases must identify a unique pipeline.')
            tokens[key] = pipeline
    return dict(version=1, accounts=accounts, pipelines=pipelines)


def load_config(root):
    return _validate(_read(Path(root)/'config.json', dict(version=1, accounts=[], pipelines=[])))


def _secrets(root):
    data = _read(Path(root)/'secrets.json', {})
    if not isinstance(data, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k,v in data.items()):
        raise ConfigError('invalid_config', 'Invalid secrets file.')
    return data


def save_account(root, payload):
    root = Path(root)
    config = load_config(root)
    record = _account(payload)
    secrets = _secrets(root)
    password = payload.get('application_password', secrets.get(record['id']))
    _text(password, 'application_password')
    secrets[record['id']] = password
    config['accounts'] = [a for a in config['accounts'] if a['id'] != record['id']] + [record]
    _validate(config)
    _atomic(root/'secrets.json', secrets)
    _atomic(root/'config.json', config)
    return record


def save_pipeline(root, payload):
    config = load_config(root)
    record = _pipeline(payload)
    config['pipelines'] = [p for p in config['pipelines'] if p['id'] != record['id']] + [record]
    _validate(config)
    _atomic(Path(root)/'config.json', config)
    return record


def delete_record(root, kind, record_id):
    config = load_config(root)
    if kind not in ('account', 'pipeline'):
        raise ConfigError('invalid_input', 'Unknown record type.')
    key = kind + 's'
    if not any(r['id'] == record_id for r in config[key]):
        raise ConfigError('not_found', 'Record not found.')
    if kind == 'account' and any(p['account_id'] == record_id for p in config['pipelines']):
        raise ConfigError('account_in_use', 'Move or delete referencing pipelines before deleting this account.')
    config[key] = [r for r in config[key] if r['id'] != record_id]
    _atomic(Path(root)/'config.json', config)
    if kind == 'account':
        secrets = _secrets(root)
        secrets.pop(record_id, None)
        _atomic(Path(root)/'secrets.json', secrets)


def resolve_pipeline(root, selector):
    config = load_config(root)
    selector = _text(selector, 'selector')
    exact = [p for p in config['pipelines'] if p['id'] == selector]
    if not exact:
        exact = [p for p in config['pipelines'] if normalize(selector) in [normalize(t) for t in [p['id'], p['name'], *p['aliases']]]]
    matches = exact or [p for p in config['pipelines'] if normalize(p['language']) == normalize(selector)]
    if not matches:
        raise ConfigError('pipeline_not_found', 'No matching pipeline; create one or choose an existing name.')
    if len(matches) != 1:
        raise ConfigError('ambiguous_pipeline', 'Choose a pipeline by ID or alias.',
                          [{'id':p['id'], 'name':p['name']} for p in matches])
    return matches[0]


def get_account(root, account_id):
    config = load_config(root)
    account = next((a for a in config['accounts'] if a['id'] == account_id), None)
    password = _secrets(root).get(account_id)
    if not account or not password:
        raise ConfigError('missing_account', 'WordPress account or its application password is missing.')
    return account, password
