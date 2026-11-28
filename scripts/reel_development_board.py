#!/usr/bin/env python3
"""Manage the local development board and its GitHub issue mirror."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clip_pipeline.development_board import Board, DEFAULT_CONFIG, load_config, seed, set_stage, sync


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(DEFAULT_CONFIG))
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('bootstrap')
    s = sub.add_parser('seed'); s.add_argument('path')
    sub.add_parser('sync')
    sub.add_parser('status')
    s = sub.add_parser('stage'); s.add_argument('number',type=int); s.add_argument('stage')
    args = parser.parse_args()
    config = load_config(args.config)
    if args.action == 'bootstrap':
        result = Board(config).ensure_project()
        Path(args.config).write_text(json.dumps(result,indent=2)+'\n')
    elif args.action == 'seed':
        payload = json.loads(Path(args.path).read_text())
        result = seed(config, (payload.get('tickets') or payload['items']) if isinstance(payload,dict) else payload)
    elif args.action == 'stage':
        result = set_stage(config, args.number,args.stage)
    elif args.action == 'sync':
        from clip_pipeline.development_queue import DevelopmentQueue
        result = sync(config,DevelopmentQueue())
    else:
        board = Board(config)
        result = {'repository':config['repository'],'url':config['board_project_url'],
                  'buckets':board.list(f'/projects/{config["project_id"]}/views/{config["view_id"]}/buckets')}
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (ValueError,RuntimeError,OSError) as exc:
        print(json.dumps({'error':str(exc)}),file=sys.stderr)
        raise SystemExit(1)
