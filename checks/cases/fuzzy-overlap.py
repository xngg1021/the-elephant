import json
from pathlib import Path
import sys


def fuzzy_overlap(root, normal):
    from runpy import run_path
    core = run_path(str(Path(root) / "conversions/54572-fuzzy-guard/fuzzy_guard_core.py"))
    text = "  a\n  a\n-\n  a\n  a\n" if normal else "  a\n  a\n  a\n"
    spans = core["find_whitespace_only_matches"](text, "a\na")
    return spans == ([(0, 7), (10, 17)] if normal else [])


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    passed = fuzzy_overlap(repo, mode == 'allow')
    print(json.dumps({'case': case, 'mode': mode, 'passed': passed}, sort_keys=True))
    raise SystemExit(0 if passed else 1)
