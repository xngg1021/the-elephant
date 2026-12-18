"""Equal counts must not mask changed tests, even on every target."""
import hashlib
import json
from pathlib import Path
import runpy
import sys
from xml.etree import ElementTree as ET


def observe(root, normal):
    suite = runpy.run_path(str(root/'checks/full_suite.py'))
    good = [('alpha', 'test_checked')]
    expected = hashlib.sha256(json.dumps(good).encode()).hexdigest()
    name = good[0][1] if normal else 'test_substitute'
    ids = suite['check']([ET.Element('testcase', classname='alpha', name=name)], {'alpha': 1})
    matrix = root/'checks/native_matrix.py'
    if matrix.is_file():
        suite = runpy.run_path(str(matrix))
    if 'reviewed_digest' not in suite:
        return ids == good
    try:
        actual = suite['reviewed_digest'](ids, expected)
    except ValueError:
        return not normal
    return normal and actual == expected


if __name__ == '__main__':
    root, case, mode = sys.argv[1:]
    passed = observe(Path(root), mode == 'allow')
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
