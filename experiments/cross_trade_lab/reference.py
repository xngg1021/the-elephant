"""Independent finite oracle for the small rectangle and integer-time fixture."""


def answer(request):
    x0, y0, x1, y1 = request["venue"]
    options = []
    for key, (a, b, c, d) in request["booths"].items():
        if not (x0 <= a < c <= x1 and y0 <= b < d <= y1):
            continue
        if request["blocked"]:
            l, bottom, r, top = request["blocked"]
            if max(l, a) < min(r, c) and max(bottom, b) < min(top, d):
                continue
        stop = request["deadline"]
        span = request["install"][key]
        ends = [start + span for prep in range(9, stop)
                for start in range(prep + 1, stop - span + 1)]
        if not ends:
            continue
        matches = [q for q in request["quotes"] if q["id"] == key]
        if len(matches) != 1 or matches[0]["unit"] != "cent":
            return {"ok": False}
        price = matches[0]["cents"] + (span + 1) * request["rate"]
        options.append((price, key, min(ends)))
    if not options:
        return {"ok": False}
    cents, key, end = min(options)
    return dict(ok=cents <= request["budget"], id=key, finish=end, cents=cents)
