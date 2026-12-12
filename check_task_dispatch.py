"""Exercise the pinned Hermes task registry against the exact candidate."""
import os
from pathlib import Path
import runpy
import tempfile

import pytest


with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
    root = Path(tmp)
    suite = runpy.run_path('conversions/54572-fuzzy-guard/test_hermes_host.py')
    with suite['_loaded_guard'](root, patch) as (plugins, _, _):
        from tools.terminal_tool import (
            clear_session_cwd, clear_task_env_overrides, register_task_env_overrides,
        )
        tasks = ('fg-left', 'fg-right')
        patch.setenv('TERMINAL_ENV', 'local')
        patch.setenv('TERMINAL_CWD', str(root))
        (root / 'sample').write_text('default')
        try:
            for task in tasks:
                work = root / task
                work.mkdir()
                (work / 'sample').write_text(task)
                register_task_env_overrides(task, {'cwd': str(work)})
            for task in tasks:
                for anchor in (*tasks, 'default'):
                    args = {'path': 'sample', 'old_string': anchor, 'new_string': 'edited'}
                    action, _ = plugins.get_pre_tool_call_directive('patch', args, task_id=task)
                    assert action == (None if task == anchor else 'block'), (task, anchor, action)
            print('TASK_DISPATCH', os.environ['CANDIDATE'], '2 registered workspaces, 6 decisions passed')
        finally:
            for task in tasks:
                clear_task_env_overrides(task)
                clear_session_cwd(task)
