"""Elephant Local: offline source tracking, without a network or host agent."""
import argparse
import json
import os
import platform
from pathlib import Path
import sqlite3
import sys

from fams.authority import RevokedWrite, Tombstones
from fams.derived import DerivedRegistry


def apply(folder, op, args):
    if any(not value.strip() or not value.isprintable() for value in args):
        raise ValueError('empty or non-printable value')
    store = Tombstones(folder / 'retired.jsonl')
    registry = DerivedRegistry(store)
    if op == 'doctor':
        machine = platform.machine().lower()
        return {'frozen': bool(getattr(sys, 'frozen', False)), 'sqlite': sqlite3.sqlite_version,
                'arch': {'amd64': 'x64', 'x86_64': 'x64', 'aarch64': 'arm64'}.get(machine, machine),
                'platform': sys.platform, 'python': platform.python_version()}
    if op == 'list':
        return registry.rows()
    if op == 'add':
        ref, parent, note = args
        if ref == parent or store.is_revoked(ref):
            raise ValueError('cannot reuse a retired identifier or link to itself')
        return registry.register(ref, 'summary', parent, text=note)
    if op == 'revoke':
        parent, reason = args
        if not any(parent in (row['ref'], row['source_ref']) for row in registry.rows()):
            raise ValueError('unknown source')
        if store.is_revoked(parent):
            return {'affected': 0, 'already_revoked': True}
        return {'affected': registry.revoke_with(store, parent, reason, 'elephant-local')}
    raise ValueError('unknown command')


def menu(folder):
    print('大象 · 本地记录   Elephant Local\n数据目录：', folder)
    while True:
        try:
            option = input('\n1 查看记录    2 新增记录    3 撤销来源    0 退出\n请选择：').strip()
            if option == '0':
                return 0
            if option == '1':
                rows = apply(folder, 'list', [])
                assert isinstance(rows, list)
                if not rows:
                    print('当前没有记录。选择 2 即可创建第一条记录。')
                for row in rows:
                    mark = '已撤销' if row['revoked'] else '有效'
                    print(f"[{mark}] {row['ref']} ← {row['source_ref']}  {row.get('text', '')}")
            elif option == '2':
                args = [input(q).strip() for q in ('记录编号：', '来源编号：', '记录内容：')]
                apply(folder, 'add', args)
                print('记录已保存。')
            elif option == '3':
                key = input('要撤销的来源编号：').strip()
                reason = input('原因：').strip()
                if input('该来源及其后续记录将永久失效。再次输入来源编号确认：').strip() == key:
                    result = apply(folder, 'revoke', [key, reason])
                    assert isinstance(result, dict)
                    print('来源已撤销。受影响的后续记录数：', result['affected'])
                else:
                    print('操作已取消。')
            else:
                print('请输入 0 至 3。')
        except (EOFError, KeyboardInterrupt):
            return 0
        except RevokedWrite:
            print('该来源已经撤销，不能继续使用。')
        except ValueError:
            print('请检查编号和内容。记录编号必须唯一，来源编号不能为空。')
        except (OSError, sqlite3.Error) as exc:
            print('本地存储错误：', exc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path.home() / '.elephant-local')
    commands = parser.add_subparsers(dest='cmd')
    for op, count in [('doctor', 0), ('list', 0), ('add', 3), ('revoke', 2)]:
        sub = commands.add_parser(op)
        if count:
            sub.add_argument('values', nargs=count)
    args = parser.parse_args()
    if os.name != 'nt':
        os.umask(0o077)
    if args.cmd is None:
        return menu(args.data)
    try:
        result = apply(args.data, args.cmd, getattr(args, 'values', []))
    except (ValueError, RevokedWrite) as exc:
        print(json.dumps({'error': 'revoked' if isinstance(exc, RevokedWrite) else 'invalid'}))
        return 2
    except (OSError, sqlite3.Error):
        print(json.dumps({'error': 'storage'}))
        return 3
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
