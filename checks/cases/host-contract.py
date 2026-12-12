"""Exercise host hook registration, task resolution and the declared hook."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace


def check(root, normal):
    folder = root/'conversions/54572-fuzzy-guard'
    spec = importlib.util.spec_from_file_location('fixture_guard',folder/'__init__.py')
    assert spec and spec.loader
    plugin = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = plugin
    spec.loader.exec_module(plugin)
    hooks = {}
    plugin.register(SimpleNamespace(register_hook=hooks.__setitem__))
    assert 'pre_tool_call' in (folder/'plugin.yaml').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)/'sample.txt'
        target.write_text('original\n',encoding='utf-8')
        calls = []
        def resolve(path, task):
            calls.append((path,task))
            return str(target)
        for mod in ['terminal_backends','terminal_backends.workspace_paths','terminal_backends.hosted_scope']:
            sys.modules[mod] = ModuleType(mod)
        workspace = sys.modules['terminal_backends.workspace_paths']
        vars(workspace).update(_resolve_path_for_task=resolve, _terminal_env_type_for_task=lambda _: 'local')
        vars(sys.modules['terminal_backends.hosted_scope'])['hosted_scope'] = lambda: None
        args = dict(path=target.name, old_string='original' if normal else 'different', new_string='edited')
        result = hooks['pre_tool_call'](tool_name='patch',args=args,task_id='fixture')
        return calls == [(target.name,'fixture')] and (result is None if normal else (result or {}).get('action') == 'block')


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = check(Path(repo),mode=='allow')
    print(json.dumps({'case':case,'mode':mode,'passed':passed},sort_keys=True))
    raise SystemExit(0 if passed else 1)
