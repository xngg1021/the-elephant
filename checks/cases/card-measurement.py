import json
from pathlib import Path
import sys
import tempfile


def card_measurement(normal):
    import backlog_watch as watch
    with tempfile.TemporaryDirectory() as tmp:
        watch.ROOT = Path(tmp)
        path = watch.ROOT / "bot/receipts/latest-card.json"
        path.parent.mkdir(parents=True)
        card = {"mechanisms": {"fired": 0 if normal else None, "required": 40}}
        path.write_text(json.dumps(card), encoding="utf-8")
        text = watch.render_markdown({"changes": [], "item_count": 0, "generated_at": "fixture"})
        line = next(s for s in text.splitlines() if "40/8 composition" in s)
        return "0/40 fired" in line if normal else "not measured" in line and "/40" not in line


if __name__ == '__main__':
    repo, case, mode = sys.argv[1:]
    sys.path.insert(0, str(Path(repo).resolve() / 'bot'))
    passed = card_measurement(mode == 'allow')
    print(json.dumps({'case': case, 'mode': mode, 'passed': passed}, sort_keys=True))
    raise SystemExit(0 if passed else 1)
