"""Lexical evidence and clause signals. A flag reports a mention, not an obligation."""

import html
import json
import re


_RESEARCH = {
    "limitation": (
        r"limitations?|caveats?|threats? to validity|applicability|generali[sz]ab\w*|"
        r"out of scope|scope (?:of|and|limits?)|limited (?:to|by|scope|sample|coverage)|"
        r"restricted to|selection bias|sampling bias|un(?:tested|validated)|"
        r"(?:small|single|biased|unrepresentative) (?:sample|cohort|study|site)|"
        r"validity|constraints?|uncertaint(?:y|ies)|preliminary (?:findings|results)|"
        r"only (?:appl\w*|valid|tested|evaluated|covers?|for)|"
        r"(?:appl\w*|valid|tested|evaluated|intended|covers?) only|"
        r"(?:not|cannot|may not) (?:appl\w*|generali[zs]e|representative|valid|tested|intended)|"
        r"may (?:fail|vary|differ)|does not (?:cover|extend|apply|generali[zs]e)"
    ),
    "revision": (
        r"revis(?:ed|ions?)|corrections?|corrected|errat(?:a|um)|corrigend(?:a|um)|"
        r"retract(?:ed|ions?)?|withdr(?:awn?|awals?|ew)|supersed\w*|amend(?:ed|ments?)|"
        r"updates?|updated|change ?log|change (?:notice|history)|version history|"
        r"replaced by|replaces (?:the |an )?(?:earlier|prior|previous|version)"
    ),
    "evaluation": (
        r"evaluat\w*|benchmark\w*|performances?|measured|metrics?|accurac(?:y|ies)|"
        r"precision|recall|f1(?:[ -]score)?|auc|auroc|bleu|rmse|latency|throughput|"
        r"(?:error|success|failure|hit) rates?|tested|testing|validation|"
        r"experiments?|experimental results|test (?:results?|scores?|set)|scored|"
        r"assess(?:ed|ment)|cross[ -]validation|ablation|tests|measurements?"
    ),
    "data": (
        r"data(?:bases?|sets?)?|corpus|corpora|sampl(?:es?|ing|ed)|provenance|"
        r"cohorts?|participants?|respondents?|annotations?|training set|test set|"
        r"observations?|survey (?:records?|responses?)|interviews?|training examples?|"
        r"collected (?:from|by|in)|drawn from|sourced from|collection methods?"
    ),
}

# Keep context searches local to a clause, including across wrapped lines.
_NEAR = r"[^.;!?]{0,90}"
_DENY = r"(?:no(?! restrictions?)|not|never|cannot|forbid\w*|prohibit\w*|restricted|barred|exclude\w*)"
_LICENSE = {
    "notice": (
        r"attribution|notices?|acknowledg(?:e?ment|e)s?|give credit|"
        rf"(?:retain|preserve|keep|include|inclusion|reproduce|display|credit|give)\b{_NEAR}"
        r"\b(?:copyright|credits?|authors?|(?:copy|text) of (?:this|the) licen[cs]e)"
    ),
    "source": (
        r"source (?:code|form|files?|availability|disclosure|distribution|offer|materials?)|"
        r"(?:corresponding|complete|modified|original|machine-readable) source|"
        rf"(?:provide|offer|make|publish|disclose|release|obtain|distribut\w*)\b{_NEAR}\bsource|"
        rf"source\b{_NEAR}\b(?:available|provided|disclosed|published|distributed)"
    ),
    "network": (
        r"networks?|remotely|remote (?:access|use|users?|interaction|service)|"
        r"(?:hosted|managed|online|web|cloud|application|public) services?|"
        r"as a service|saas|hosting|over the internet|service providers?"
    ),
    "patent": r"patents?|patentable|patented",
    "noncommercial": (
        r"non[ -]?commercial\w*|not[ -]for[ -]profit|for non[ -]?profit (?:use|purposes)|"
        rf"{_DENY}\b{_NEAR}\b(?:commercial\w*|for profit|resell|sell)|"
        rf"commercial\w*\b{_NEAR}\b(?:{_DENY}|requires?|separate licen[cs]e)"
    ),
    "restriction": (
        r"(?:use|usage|user|field[ -]of[ -]use|purpose) restrictions?|restricted use|"
        r"(?:for|to) (?:research|internal|academic|educational|personal|private|evaluation|"
        r"non[ -]?commercial|testing) (?:purposes? |use )?only|"
        r"only (?:for|by|in|be used|use[ds]?)|(?:use[ds]?|available|permitted) (?:solely|only)|"
        rf"{_DENY}\b{_NEAR}\b(?:use[ds]? (?:for|in|by|to|as)|purposes?|military|weapons?|"
        r"surveillance|discrimination|law enforcement|human rights)|"
        rf"{_DENY}\b{_NEAR}\buse (?:this|the|it|our) (?!name|logo|mark){_NEAR}\b(?:for|to|in|by|as)|"
        rf"(?:use|using|deployment) (?!of (?:the )?(?:name|logo|mark)){_NEAR}"
        r"\b(?:prohibited|forbidden|restricted|disallowed|not permitted)"
    ),
    "exception": (
        r"exceptions?|special (?:permission|grant|right)s?|additional permissions?|"
        r"waivers?|except that|notwithstanding|exempt(?:ion|ed)?s?"
    ),
    "trademark": (
        r"trade[ -]?(?:marks?|names?)|service marks?|logos?|branding|"
        rf"names?\b{_NEAR}\b(?:endorse|promote|advertis\w*|may not be used)|"
        rf"(?:use|using) (?:the |our |their )?names?\b{_NEAR}\b(?:permission|consent)"
    ),
    "copyleft": (
        r"copyleft|reciproc(?:al|ity)|share[ -]?alike|"
        r"(?:same|identical|equivalent) (?:licen[cs]e|terms|conditions)|"
        r"(?:modified|derivative|combined|whole|adaptations?|modifications?|changes|"
        rf"redistribut\w*|distribut\w* must|distributions? of)\b{_NEAR}"
        r"\bunder (?:the terms of )?(?:this|the original) licen[cs]e|"
        rf"(?:must|shall) licen[cs]e\b{_NEAR}\b(?:as a whole|under this licen[cs]e)"
    ),
}
_SIGNALS = {
    kind: {name: re.compile(rf"\b(?:{expr})\b", re.I) for name, expr in groups.items()}
    for kind, groups in (("research", _RESEARCH), ("license", _LICENSE))
}

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_BLOCK = re.compile(r"<!--|</?(?:pre|code|script|style|nav)\b[^<>]*>", re.I)
_TAG = re.compile(r"<(/?[a-z][\w-]*)(?:\s[^<>]*)?/?>", re.I)
_ATTR = re.compile(r"""\s(href|src|data|poster)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.I)
_NAV = re.compile(r"\[(?:home|back|next|prev(?:ious)?|back to top|table of contents)\]\([^)\n]*\)", re.I)
_SKIP_REL = re.compile(r"""\srel\s*=\s*["']?(?:stylesheet|icon|prev|next|home|preload)\b""", re.I)
_FIELD = r"(?:refs?|references?|evidence|attachments?|links?|urls?|paths?|files?|href|src|documents?)"
_REF = re.compile(
    r"\]\([ \t]*|^ {0,3}\[[^\]\n]+\]:[ \t]*|"
    rf"""(?:^|[\s{{,])["']?{_FIELD}["']?[ \t]*[:=][ \t]*""", re.I | re.M)
_TOKEN = re.compile(r"""[^\s<>"'`\[\]{}|]+""")
_FILE = re.compile(
    r"[\w~./%+@()=-]+\.(?:x?html?|mdx?|markdown|rst|txt|pdf|docx?|odt|tex|bib|rtf|"
    r"csv|tsv|xlsx?|ods|jsonl?|ndjson|ya?ml|xml|parquet|feather|zip|gz|tar|bz2|xz|dat|"
    r"png|jpe?g|svg|webp|gif|tiff?|ipynb|py|r|sql|log|toml|mp4|wav|pptx?)", re.I)
_WEB = re.compile(r"https?://[^/?#\s]+", re.I)
_SCHEME = re.compile(r"[a-z][\w+.-]*:", re.I)
_FOLDER = re.compile(r"(?:docs?|evidence|artifacts?|appendices|reports?|supplements?|assets)/[^/]", re.I)


def _decode(value):
    # Avoid oversized integer conversions for malformed character references.
    return html.unescape(re.sub(r"&#(?:[0-9]{12,}|[xX][\da-fA-F]{12,});?", "\ufffd", value))


def _structured(text, add):
    """Read explicit JSON reference arrays, including extensionless destinations."""
    try:
        stack = [(json.loads(text), False)]
    except (ValueError, RecursionError):
        return text
    prose = []
    while stack:
        item, linked = stack.pop()
        if isinstance(item, dict):
            prose.extend(k.replace("_", " ") for k in item)
            stack.extend((v, re.fullmatch(_FIELD, k, re.I)) for k, v in reversed(item.items()))
        elif isinstance(item, list):
            stack.extend((v, linked) for v in reversed(item))
        elif isinstance(item, str):
            if linked:
                add(item)
            else:
                prose.append(item)
    return "\n".join(prose)


def _prose(text):
    """Skip fenced code and non-prose HTML blocks without backtracking over tails."""
    fence = None
    lines = []
    for line in text.splitlines():
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not line[mark.end():].strip():
                fence = None
        elif mark:
            fence = mark[1]
            lines.append("")
        else:
            lines.append(line)
    text = "\n".join(lines)
    parts = []
    start = 0
    while match := _BLOCK.search(text, start):
        parts.append(text[start:match.start()])
        tag = match[0].lower()
        start = match.end()
        if not tag.startswith("</"):
            end = "-->" if tag == "<!--" else "</" + re.match(r"<(\w+)", tag)[1] + ">"
            close = re.compile(re.escape(end), re.I).search(text, start)
            if not close:
                break
            start = close.end()
    else:
        parts.append(text[start:])
    return re.sub(r"`[^`\n]*`", " ", " ".join(parts))


def _trim(value):
    value = value.rstrip(".,;:!?")
    extra = value.count(")") - value.count("(")
    if extra > 0:
        value = value[:len(value) - min(extra, len(value) - len(value.rstrip(")")))]
    return value


def _references(text, add):
    """Read link destinations, reference definitions and labelled fields."""
    pieces = []
    pos = 0
    while marker := _REF.search(text, pos):
        start = marker.end()
        pieces.append(text[pos:start])
        if start == len(text):
            return "".join(pieces)
        opener = text[start]
        inline = marker[0].startswith("](")
        if opener in "<\"'":
            end = text.find(">" if opener == "<" else opener, start + 1, start + 4097)
            if end != -1 and "\n" not in text[start:end]:
                add(text[start+1:end])
                pos = end + 1
                continue
        depth = 0
        end = start
        separators = "" if inline else "[]{}" if _WEB.match(text, start) else "[]{},"
        while end < len(text) and not text[end].isspace() and text[end] not in '"\'<>':
            if text[end] in separators:
                break
            if text[end] == "\\" and end + 1 < len(text) and text[end+1] in "()":
                end += 2
                continue
            if text[end] == "(":
                depth += 1
            elif text[end] == ")":
                if not depth:
                    break
                depth -= 1
            end += 1
        value = text[start:end]
        if inline or marker[0].lstrip().startswith("[") or any(c in value for c in "/.#"):
            add(re.sub(r"\\([()])", r"\1", value) if inline else _trim(value))
            pos = end
        else:
            pos = start
    pieces.append(text[pos:])
    return " ".join(pieces)


def extract(text: str, kind: str) -> dict:
    """Return unique literal targets and lexical signals in deterministic order."""
    patterns = _SIGNALS[kind]
    refs = set()

    def add(raw):
        value = _decode(raw.strip())
        path = re.split(r"[?#]", value, 1)[0]
        if (path.strip("./") and not (_SCHEME.match(value) and not _WEB.match(value))
                and not re.fullmatch(r"[^/@\s]+@[^/@\s]+", path)):
            refs.add(value)

    def markup(match):
        if _SKIP_REL.search(match[0]):
            return " "
        if match[1].lower() in {"a", "area", "img", "iframe", "object",
                                "embed", "source", "video", "audio", "link"}:
            for attr in _ATTR.finditer(match[0]):
                add(next(v for v in attr.groups()[1:] if v is not None))
        return " "

    def bare(match):
        value = _trim(match[0].lstrip("("))
        path = re.split(r"[?#]", value, 1)[0]
        if (_WEB.match(value) or _FILE.fullmatch(path)
                or path.startswith(("../", "./")) or _FOLDER.match(path)):
            add(value)
            return " "
        return match[0]

    if text.lstrip().startswith(("[", "{")):
        text = _structured(text, add)
    body = _references(_TAG.sub(markup, _NAV.sub(" ", _prose(text))), add)
    body = " ".join(_decode(_TOKEN.sub(bare, body)).split())
    flags = [name for name, pattern in patterns.items() if pattern.search(body)]
    return {"refs": sorted(refs), "flags": sorted(flags)}
