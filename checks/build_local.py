"""Build an OS-specific Elephant Local archive. No ARK credentials or ledger data."""
import hashlib
from importlib.metadata import distribution
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def build(out):
    out.mkdir(parents=True, exist_ok=True)
    arch = platform.machine().lower()
    arch = {'amd64': 'x64', 'x86_64': 'x64', 'aarch64': 'arm64'}.get(arch, arch)
    system = {'win32': 'windows', 'darwin': 'macos', 'linux': 'linux'}[sys.platform]
    target = f'{system}-{arch}'
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        app = base / 'Elephant Local'
        app.mkdir()
        subprocess.run([sys.executable, '-I', '-m', 'PyInstaller', '--clean', '--noconfirm',
                        '--noupx', '--onefile', '--console', '--name', 'Elephant',
                        *(['--python-option', 'X utf8'] if system == 'windows' else []),
                        '--specpath', base, '--distpath', app, '--workpath', base/'build',
                        ROOT/'proto/elephant_local.py'], cwd=base, check=True)
        if system == 'macos':
            script = app/'Elephant.command'
            script.write_bytes(b'#!/bin/sh\nexec "${0%/*}/Elephant" "$@"\n')
            script.chmod(0o755)
        exe = app/('Elephant.exe' if system == 'windows' else 'Elephant')
        probe = json.loads(subprocess.check_output([exe, 'doctor'], timeout=60))
        if not probe['frozen'] or probe['arch'] != arch or probe['platform'] != sys.platform:
            raise RuntimeError('incorrect runtime')
        (app/'LICENSE.txt').write_bytes((ROOT/'LICENSE').read_bytes())
        py = Path(sys.base_prefix)
        candidates = [py/'LICENSE.txt', Path(platform.__file__).parent/'LICENSE.txt',
                      py/'lib'/('python%d.%d' % sys.version_info[:2])/'LICENSE.txt']
        license_path = next(f for f in candidates if f.is_file())
        (app/'PYTHON-LICENSE.txt').write_bytes(license_path.read_bytes())
        pi = distribution('pyinstaller')
        copying = next(x for x in pi.files if x.name == 'COPYING.txt')
        (app/'PYINSTALLER-COPYING.txt').write_bytes(pi.locate_file(copying).read_bytes())
        (app/'README.txt').write_text(
            'Elephant Local · 大象本地记录试用版\n'
            'macOS 请双击 Elephant.command，Windows 请双击 Elephant.exe，Linux 请在目录内运行 ./Elephant。\n'
            '选择 2 新增记录。示例：记录 A 的来源是材料 S，记录 B 的来源是 A。选择 1 查看。\n'
            '选择 3 并确认撤销 S 后，A 和 B 均永久失效。历史记录仍然可见。\n'
            '程序将明文数据保存在个人主目录的 .elephant-local 文件夹。请用测试材料试用。\n'
            '本包只提供本地来源记录和撤销，不含在线发布、Hermes 或 ARK。\n', encoding='utf-8')
        archive = out / f'Elephant-Local-{target}.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            for item in sorted(app.iterdir()):
                z.write(item, 'Elephant Local/' + item.name)
        receipt = dict(target=target, runtime=probe, archive=archive.name,
                       sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                       executable=hashlib.sha256(exe.read_bytes()).hexdigest())
        (out/'receipt.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
        print(json.dumps(receipt))


if __name__ == '__main__':
    build(Path(sys.argv[1]).resolve())
