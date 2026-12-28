#!/usr/bin/env python3
"""JSON command boundary. Translation is performed by the host agent, never here."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

from story_wp_lib import config


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise config.ConfigError('invalid_arguments', 'Invalid command arguments; see --help.')


def read_input(path):
    try:
        data = json.load(sys.stdin) if path == '-' else json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        raise config.ConfigError('invalid_input', 'Cannot read UTF-8 JSON input.') from None
    if not isinstance(data, dict):
        raise config.ConfigError('invalid_input', 'Input must be a JSON object.')
    return data


def parser():
    p = Parser(description=__doc__)
    commands = p.add_subparsers(dest='command', required=True, parser_class=Parser)
    commands.add_parser('doctor')
    for kind in ('account', 'pipeline'):
        group = commands.add_parser(kind).add_subparsers(dest='action', required=True, parser_class=Parser)
        group.add_parser('list')
        group.add_parser('save').add_argument('--input', required=True)
        group.add_parser('delete').add_argument('id')
        if kind == 'account':
            group.add_parser('check').add_argument('id')
    commands.add_parser('resolve').add_argument('selector')
    fetch = commands.add_parser('fetch')
    fetch.add_argument('url')
    fetch.add_argument('--output', required=True)
    commands.add_parser('categories').add_argument('account_id')
    publish = commands.add_parser('publish')
    publish.add_argument('selector')
    publish.add_argument('--input', required=True)
    publish.add_argument('--status', choices=['draft','publish'])
    return p


def execute(args):
    root = config.config_dir()
    if args.command == 'doctor':
        missing = [name for name in ('requests','bs4') if importlib.util.find_spec(name) is None]
        return {'ready':sys.version_info >= (3,10) and not missing, 'python':'.'.join(map(str,sys.version_info[:3])), 'missing':missing}
    if args.command == 'resolve':
        return config.resolve_pipeline(root, args.selector)
    if args.command == 'fetch':
        from story_wp_lib.source import fetch_article
        article = fetch_article(args.url)
        with open(args.output, 'w', encoding='utf-8') as stream:
            json.dump(article, stream, ensure_ascii=False, indent=2)
        return {'path':str(Path(args.output).resolve()), 'title':article['title']}
    if args.command in ('publish','categories') or (args.command == 'account' and args.action == 'check'):
        from story_wp_lib.wordpress import WordPressClient
        pipeline = config.resolve_pipeline(root,args.selector) if args.command == 'publish' else None
        account_id = pipeline['account_id'] if pipeline else args.account_id if args.command == 'categories' else args.id
        account, password = config.get_account(root,account_id)
        client = WordPressClient(account,password)
        if args.command == 'publish':
            return client.publish(read_input(args.input), pipeline, args.status)
        return client.categories() if args.command == 'categories' else client.check_account()
    if args.action == 'list':
        return config.load_config(root)[args.command+'s']
    if args.action == 'save':
        function = config.save_account if args.command == 'account' else config.save_pipeline
        return function(root, read_input(args.input))
    config.delete_record(root, args.command, args.id)
    return {'deleted':args.id}


def main(argv=None):
    try:
        args = parser().parse_args(argv)
        data = execute(args)
        warnings = data.get('warnings',[]) if isinstance(data,dict) else []
        print(json.dumps({'ok':True, 'data':data, 'warnings':warnings}, ensure_ascii=False))
        return 0
    except config.ConfigError as error:
        result = {'ok':False,'error':{'code':error.code,'message':str(error)}}
        if error.candidates:
            result['candidates'] = error.candidates
        print(json.dumps(result, ensure_ascii=False))
        return 2
    except Exception as error:
        # Domain error messages are controlled; never serialize arbitrary exceptions.
        domain = (type(error).__name__, type(error).__module__)
        if domain in {('SourceError','story_wp_lib.source'),('WordPressError','story_wp_lib.wordpress')}:
            code, message = error.code, str(error)
        else:
            code, message = 'operation_failed', 'Operation failed; check environment, input and file permissions.'
        print(json.dumps({'ok':False,'error':{'code':code,'message':message}}))
        return 4 if getattr(error,'unknown',False) is True and domain == ('WordPressError','story_wp_lib.wordpress') else 3


if __name__ == '__main__':
    raise SystemExit(main())
