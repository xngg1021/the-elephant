"""English to French print fixture. Only the domain inputs and adapters change."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import threading

from babel.messages.pofile import read_po
from PIL import Image, ImageDraw

from boundary import Gate, encode, observe
from flow import execute, latest

SOURCE = "%(who)s: %(book)s"
GOOD = "Livre %(book)s par %(who)s"
SIZE = [256, 96]
OWNERS = {"catalog": "editor", "art": "designer"}


def put(folder, data, suffix):
    folder.mkdir(exist_ok=True)
    name = hashlib.sha256(data).hexdigest() + suffix
    if (folder / name).exists():
        read(folder, name)
    else:
        (folder / name).write_bytes(data)
    return name


def png(image):
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def read(folder, name):
    if not re.fullmatch(r"[0-9a-f]{64}\.(po|png)", name):
        raise ValueError("invalid asset")
    data = (folder / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != name.split(".")[0]:
        raise ValueError("asset drift")
    return BytesIO(data)


def proof(root, view):
    catalog = read_po(read(root, view["catalog"]), locale="fr")
    issues = [str(exc) for _, errors in catalog.check() for exc in errors]
    text = catalog.get(SOURCE).string
    # For this fixed two-field format the publisher also requires both names.
    missing = sorted({"book", "who"} - set(re.findall(r"%\((\w+)\)s", text)))
    result = dict(text=text, issues=issues, missing=missing)
    if issues or missing:
        return dict(result, ok=False, reason="PLACEHOLDER")
    return dict(result, ok=True)


def preflight(root, view):
    with Image.open(read(root, view["art"])) as image:
        image.load()
        pixels = list(image.size)
    result = dict(file=view["art"], pixels=pixels)
    if pixels != SIZE:
        return dict(result, ok=False, reason="DIMENSIONS")
    return dict(result, ok=True)


def render(root, checked):
    with Image.open(read(root, checked["preflight"]["file"])) as page:
        caption = checked["proof"]["text"] % {"book": "Les jardins", "who": "le collectif"}
        ImageDraw.Draw(page).text((8, 35), caption, fill="black")
        return png(page)


def review(root, request, outputs):
    """Reopen inputs and validate the delivered page without writing any file."""
    try:
        text, layout = proof(root, request), preflight(root, request)
        if not (text["ok"] and layout["ok"] and outputs["merge"]["ok"]):
            return False
        page = read(root / "merged", outputs["merge"]["file"]).getvalue()
        return (text == outputs["proof"] and layout == outputs["preflight"]
                and page == render(root, outputs) and list(Image.open(BytesIO(page)).size) == SIZE)
    except (KeyError, OSError, ValueError, TypeError):
        return False


def issue(root, revision, request, actor, returned=False, barrier=None):
    def lane(fn, view):
        if barrier:
            barrier.wait()
        return fn(root, view)

    steps = [
        ("proof", "translator", ("catalog",), lambda v: lane(proof, v)),
        ("preflight", "printer", ("art",), lambda v: lane(preflight, v)),
        ("merge", "compositor", ("proof", "preflight"),
         lambda v: dict(ok=True, file=put(root / "merged", render(root, v), ".png"))),
    ]
    row = execute(Gate(root, "C"), steps, lambda r, o: review(root, r, o), "edition",
                  revision, request, OWNERS, actor, returned=returned)
    text = row["outputs"]["proof"]
    status, count = observe(root, row["key"], row.get("payload", {}))
    assert status == ("delivered" if row["state"] == "sent" else "absent")
    return dict(revision=revision, state=row["state"], ran=row["ran"], writes=count,
                babel_errors=len(text["issues"]), missing=text["missing"],
                pixels=row["outputs"]["preflight"]["pixels"])


def run(folder: Path):
    folder.mkdir(parents=True)
    barrier = threading.Barrier(2, timeout=5)
    events = []
    cases = [(GOOD, 256), (GOOD.replace("book", "other"), 256), ("Par %(who)s", 256),
             (GOOD, 256), (GOOD, 255), (GOOD, 256)]
    for revision, (translation, width) in enumerate(cases, 1):
        po = f'#, python-format\nmsgid "{SOURCE}"\nmsgstr "{translation}"\n'
        art = png(Image.new("RGB", (width, SIZE[1]), "ivory"))
        request = dict(catalog=put(folder, po.encode(), ".po"), art=put(folder, art, ".png"))
        actor = "editor" if revision < 5 else "designer"
        events.append(issue(folder, revision, request, actor, returned=revision == 6,
                            barrier=barrier if revision == 1 else None))
    resumed = subprocess.check_output([sys.executable, str(Path(__file__).resolve()),
                                       str(folder)], timeout=20)
    events.append(json.loads(resumed))
    return dict(parallel=not barrier.broken and events[0]["state"] == "sent", events=events)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    saved = latest(root / "edition")
    assert saved["state"] == "returned" and "approval" not in saved
    print(encode(issue(root, saved["revision"], saved["request"], "next-shift")))
