"""Exercise both historical and ordinary public views with only stdlib inputs."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile


def check(root, normal):
    with tempfile.TemporaryDirectory() as tmp:
        ledger, out = Path(tmp) / "ledger", Path(tmp) / "pages"
        ledger.mkdir()
        home = '<h1>Archive</h1>' if normal else '<h1>Private repository</h1><a href="ANSWER.html">Draft</a>'
        (ledger / "index.html").write_text(home, encoding="utf-8")
        receipt = "ordinary evidence" if normal else "ordinary evidence, 40/40 fired"
        (ledger / "receipt.txt").write_text(receipt, encoding="utf-8")
        if not normal:
            (ledger / "ANSWER.txt").write_text("WITHHELD", encoding="utf-8")
        renderer = root / "render_site.py"
        command = [sys.executable, "-I", "-S"]
        if hashlib.sha256(renderer.read_bytes()).hexdigest() == "6bbcf8cdda0f2af2a191475ae0599ce8600f0db4d47d6f43e281d7751f4c10e7":
            # The 620096c renderer eagerly imports Markdown even for a .txt input.
            # Supply an empty namespace only on those exact bytes. Any use of
            # the Markdown API is an error. The native suite renders actual .md.
            command += ["-c", "import runpy,sys,types; sys.modules['markdown']=types.ModuleType('markdown'); "
                        "sys.argv.pop(0); runpy.run_path(sys.argv[0],run_name='__main__')"]
        subprocess.run([*command, str(renderer),
                        "--ledger", str(ledger), "--out", str(out)],
                       check=True, stdout=subprocess.DEVNULL)
        page = (out / "receipt.txt.html").read_text(encoding="utf-8")
        hub = (out / "index.html").read_text(encoding="utf-8")
        if "ordinary evidence" not in page:
            raise RuntimeError("fixture did not render")
        if normal:
            return "Archive" in hub
        if ("Private repository" in hub or "ANSWER" in hub or (out / "ANSWER.txt.html").exists()
                or "Historical record" not in page or "40/40" in page):
            return False
        # Exercise the public hub with an already rendered summary, without Markdown.
        packet = out / "conversions/sample/PACKET.html"
        packet.parent.mkdir(parents=True)
        packet.write_text("Summary", encoding="utf-8")
        render_hub = runpy.run_path(str(renderer))["render_hub"]
        render_hub(ledger / "index.html", out, dict(engine_sha="a" * 40, ledger_sha="b" * 40))
        return 'href="conversions/sample/PACKET.html"' in (out / "index.html").read_text(encoding="utf-8")


if __name__ == "__main__":
    root, case, mode = sys.argv[1:]
    passed = check(Path(root), mode == "allow")
    print(json.dumps({"case": case, "mode": mode, "passed": passed}, sort_keys=True))
    raise SystemExit(int(not passed))
