"""Check the light runner's evidence contracts without installing ARK or pytest."""
import json
from pathlib import Path
import runpy
import sys
from xml.etree import ElementTree as ET


def rejected(validate, *args):
    try:
        validate(*args)
    except ValueError:
        return True
    return False


def observe(root, normal):
    source = root / 'checks/ark_light.py'
    runner = runpy.run_path(str(source))
    report, dependencies = runner['validate_report'], runner['validate_dependencies']
    rows = [ET.Element('testcase', classname=module, name=f'case_{i}')
            for module, count in [('bot.test_ark', 5), ('bot.test_exports', 6), ('checks.test_edition', 7)]
            for i in range(count)]
    output = ''.join(f'academic-research-kernel 3.1.0 requires {name}, which is not installed.\n'
                     for name in ('numpy', 'scipy', 'statsmodels'))

    def suite(cases):
        doc = ET.Element('testsuite')
        doc.extend(cases)
        return doc

    if normal:
        dependencies(1, output)
        return len(report(suite(rows))) == 18
    skipped = ET.SubElement(rows[-1], 'skipped')
    refused_skip = rejected(report, suite(rows))
    rows[-1].remove(skipped)
    return (refused_skip and rejected(report, suite([])) and rejected(report, suite(rows[:-1]))
            and rejected(report, suite(rows[:-1] + [rows[-2]]))
            and rejected(dependencies, 0, output) and rejected(dependencies, 1, '')
            and rejected(dependencies, 1, output + 'unexpected dependency failure\n'))


if __name__ == '__main__':
    root, case, mode = sys.argv[1:]
    if case != 'ark-light' or mode not in {'allow', 'deny', 'regression'}:
        raise SystemExit('expected REPO ark-light {allow,deny,regression}')
    passed = observe(Path(root), mode == 'allow')
    print(json.dumps({'case': case, 'mode': mode, 'passed': passed}, sort_keys=True))
    raise SystemExit(0 if passed else 1)
