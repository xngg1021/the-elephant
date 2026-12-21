"""Offline extraction of document references and review signals."""

import html
import json
import re
import unicodedata
from html.parser import HTMLParser


def _words(value):
    value = unicodedata.normalize("NFKC", value).replace("\u00ad", "")
    value = re.sub(r"([a-z])([A-Z])(?=[a-z])", r"\1 \2", value)
    return re.sub(r"[\W_]+", " ", value.casefold()).strip()


def _rules(**items):
    return {label: re.compile(r"\b(?:" + pattern + r")\b")
            for label, pattern in items.items()}


_RESEARCH = _rules(
    limitation=(
        r"limitations?|limited (?:to|by|in|scope|applicability|coverage)|caveats?|"
        r"qualifications?|qualifiers?|constraints?|scope|applicability|"
        r"threats? to (?:\w+ )?validity|external validity|bias(?:es|ed)?|"
        r"generali[sz](?:e[ds]?|ing|ability|ation)|extrapolat\w*|"
        r"(?:only|solely) (?:appl\w*|valid|tested|evaluated|intended|for|covers?)|"
        r"appl\w* only|valid only|restricted to|"
        r"(?:not|never) (?:been )?(?:applicable|representative|suitable|valid|"
        r"reliable|intended|designed|recommended|tested|validated|supported|apply)|"
        r"(?:may|can|might|could) (?:not work|fail)|failure modes?|"
        r"underperforms?|out of distribution|cautions?|warnings?|disclaimers?"
    ),
    revision=(
        r"revis(?:ions?|ed|ing)|retract\w*|withdraw\w*|withdrew|supersed\w*|"
        r"errat(?:a|um)|corrigend(?:a|um)|correct(?:ed|ions?)|amend(?:ed|ments?)|"
        r"updat(?:e[ds]?|ing)|change ?logs?|change[ds]|change (?:notice|history)|"
        r"replaces?|replaced by|deprecat\w*|new(?:er)? version|version history|"
        r"previous (?:version|edition)|addend(?:a|um)|expression of concern"
    ),
    evaluation=(
        r"evaluat\w*|evals?|benchmarks?|benchmark(?:ed|ing)|performance|"
        r"metrics?|accurac(?:y|ies)|precision|recall|f ?1(?: score)?|"
        r"(?:roc )?auc|auroc|bleu|rouge|perplexity|mse|rmse|mae|"
        r"error (?:rates?|analysis)|(?:absolute|squared|classification) error|"
        r"test(?:ing)? (?:set|results?|scores?)|held out|experimental results?|"
        r"ablations?|success rates?|throughput|latency|human assessment|"
        r"(?:achieved|reported|measured|model|mean|average) scores?|scored"
    ),
    data=(
        r"data ?sets?|data|corpora|corpus|provenance|sampl(?:e[ds]?|ing)|"
        r"annotations?|training (?:examples?|set|material|records?)|"
        r"train(?:ing)? (?:validation )?test splits?|sampling frame|"
        r"collection of (?:examples|documents|records|images)|"
        r"(?:surveyed|recruited|collected|curated) (?:from|by|\d+)|"
        r"participants?|respondents?|observational records?"
    ),
)

_LICENSE = _rules(
    notice=(
        r"notices?|attributions?|attribut(?:e|ed) (?:the|to)|"
        r"acknowledg(?:e?ments?|e the)|give (?:appropriate )?credit|"
        r"(?:keep|preserve|include|retain|reproduce|display|maintain) "
        r"(?:\w+ ){0,5}(?:copyright|credits?|disclaimer|license text)|"
        r"credit (?:the|must)|copyright (?:and|statement)"
        r"|(?:include|attach|supply|provide) (?:a )?copy of (?:this|the) licen[cs]e"
    ),
    source=(
        r"source (?:code|form|files?|availability|disclosure|distribution|materials?)|"
        r"corresponding source|preferred form (?:of|for)|"
        r"(?:publish|convey|provide|share|obtain|include|offer|release|"
        r"deliver|access|receive|distribut\w*|disclos\w*|supply|make) "
        r"(?:\w+ ){0,5}sources?|sources? (?:must|shall|available)|"
        r"written offer|provide (?:your |the )?modifications"
    ),
    network=(
        r"networks?|networked|saas|software as a service|"
        r"hosted|hosting|online services?|web services?|"
        r"remote(?:ly)?|over the internet|via (?:an? )?api|"
        r"cloud (?:services?|providers?|use)|as a service|"
        r"(?:managed|public|commercial) services?"
    ),
    patent=r"patents?|patent(?:able|ed|ing)",
    noncommercial=(
        r"non ?commercial\w*|not for profit|non ?profit|nc (?:use|only)|cc by nc|"
        r"(?:no|not|except|excluding|prohibit\w*|forbid\w*|restrict\w*|"
        r"cannot|never|without) (?:\w+ ){0,6}(?:commercial\w*|for profit)|"
        r"commercial\w* (?:\w+ ){0,5}(?:prohibited|forbidden|restricted|"
        r"disallowed|not (?:permitted|allowed|authorized)|requires? (?:\w+ )?"
        r"(?:license|permission|consent))|not for (?:sale|resale)"
    ),
    restriction=(
        r"fields? of (?:use|endeavou?r)|use (?:restrictions?|limitations?|policy)|"
        r"acceptable use|prohibited uses?|restricted uses?|"
        r"(?:academic|research|educational|education|personal|evaluation|"
        r"internal|testing|private|scientific|development) (?:purposes? |use )?only|"
        r"(?:only|solely|exclusively|restricted|limited) (?:to |for |by )?"
        r"(?:\w+ ){0,2}(?:research|academic|educational|education|personal|"
        r"internal|private|evaluation|qualified|individuals|institutions|development)|"
        r"(?:not|never|no|cannot|prohibit\w*|forbid\w*|exclud\w*) "
        r"(?:\w+ ){0,4}used? (?:it |the (?:program|software|work|product) )?(?:for|in|by|to) "
        r"(?!(?:any )?commercial|profit|endorse|promote|advertise|publicity)\w+|"
        r"military|weapons?|surveillance|nuclear|law enforcement|"
        r"(?:unlawful|illegal|harmful|discriminatory) (?:activities|purposes?|use)|"
        r"(?:not for|no) production|production use (?:is )?(?:prohibited|forbidden|not permitted)"
    ),
    exception=(
        r"exceptions?|exemptions?|special (?:permissions?|rights?|grant)|"
        r"additional permissions?|linking permission|permitted exception|"
        r"permission (?:is )?(?:also|additionally) granted|waivers?"
    ),
    trademark=(
        r"trade ?marks?|trade names?|brand(?:ing|s| names?)?|service marks?|"
        r"logos?|names? (?:of (?:\w+ ){1,12})?(?:may|shall|must) not be used|"
        r"(?:name|names) (?:\w+ ){0,12}endorse|"
        r"use (?:of )?(?:\w+ ){0,4}names? (?:in|for|to)|"
        r"(?:neither|nor) the names? of"
    ),
    copyleft=(
        r"copy ?left|share ?alike|reciproc(?:al|ity)|cc by (?:nc )?sa|"
        r"(?:same|identical|equivalent) (?:\w+ ){0,2}(?:licen[cs]e|terms|conditions)|"
        r"(?:must|shall|derivatives?|derived|modified|modifications?) (?:\w+ ){0,8}"
        r"under (?:the terms of )?"
        r"(?:this|these) (?:licen[cs]e|terms|conditions)|"
        r"as a whole under (?:this|the)"
    ),
)

_WEB = re.compile(r"https?://[^\s<>\x22\x27`“”‘’]+", re.I)
_SUFFIX = re.compile(
    r"\.(?:pdf|md|markdown|mdx|txt|text|rst|rtf|docx?|odt|pptx?|xlsx?|ods|"
    r"html?|xhtml|tex|bib|ris|xml|ya?ml|toml|ini|json(?:l|ld|5)?|ndjson|"
    r"csv|tsv|parquet|arrow|feather|pkl|npy|npz|h5|ipynb|py|r|sh|sql|"
    r"zip|tar|gz|bz2|xz|tgz|7z|rar|png|jpe?g|gif|webp|svg|tiff?|"
    r"mp[34]|wav|webm|diff|patch|log|sha256|asc|ts|js|css)$", re.I)
_SCHEME = re.compile(r"[a-z][\w+.-]*:", re.I)
_NAMED = re.compile(r"(?:^|/)(?:readme|licen[cs]e|copying|changelog|notice|authors)$", re.I)
_FIELD = re.compile(
    r"(?:ref(?:erence)?s?|evidence|sources?|support(?:ing)?(?: documents?)?|"
    r"documents?|artifacts?|citations?|attachments?|links?|files?|"
    r"(?:file )?paths?|href|src|urls?|uris?|targets?|appendi(?:x|ces))$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_LINK = re.compile(r"\]\(|^ {0,3}\[(?!\^)[^\]\n]+\]:[ \t]*(?:\n[ \t]*)?", re.M)
_TITLE = re.compile(r"""\s+(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\([^()\n]*\))""")
_NAV = {"next", "previous", "prev", "back", "home", "top", "back to top", "up", "menu"}
_ATTRIBUTE = {"href", "src", "cite", "poster", "data-src", "xlink:href"}
_HIDDEN = {"code", "pre", "style", "script", "nav", "template", "samp"}
_QUOTES = re.compile(r"""(?<!\w)(?:"([^"\n]+)"|'([^'\n]+)')""")
_BACKSLASH = re.compile(r"\\([!-/:-@\[-`{-~])")


def _path(value):
    base = re.split(r"[?#]", value, 1)[0]
    return bool(_SUFFIX.search(base) or ("/" in base and _NAMED.search(base)) or
                (base.startswith(("./", "../", "/")) and not base.endswith("/")))


def _trim(value):
    value = value.rstrip(".,:;!?，。：；！？、")
    for left, right in ("()", "[]", "{}", "（）"):
        if value.endswith(right):
            excess = value.count(right) - value.count(left)
            if excess > 0:
                value = value[:-excess]
    return value


def _blocks(text):
    fence = ""
    previous_blank = True
    for line in text.splitlines():
        line = re.sub(r"^(?: {0,3}> ?)+", "", line)
        body = line.lstrip()
        if fence:
            if body.startswith(fence) and not body.rstrip(fence[0]).strip():
                fence = ""
            continue
        marker = _FENCE.match(line)
        if marker:
            fence = marker[1]
            previous_blank = True
            yield ""
        elif previous_blank and line.startswith(("    ", "\t")):
            continue
        else:
            previous_blank = not body
            yield line


def _inline(text):
    """Pair runs of backticks by length, even across line breaks."""
    ticks = list(re.finditer(r"`+", text))
    if not ticks:
        return text
    end = {len(run[0]): run.start() for run in ticks}
    cursor = width = 0
    parts = []
    for run in ticks:
        length = len(run[0])
        if width == 0 and run.start() < end[length]:
            parts.append(text[cursor:run.start()])
            width = length
            start = run.end()
        elif length == width:
            literal = text[start:run.start()].strip()
            if _path(literal) and not _SCHEME.match(literal) and not re.search(r"\s", literal):
                parts.append(literal)
            width = 0
            cursor = run.end()
    parts.append(text[cursor:])
    return " ".join(parts)


def _destination(text, index):
    """Read a Markdown destination, preserving balanced internal parentheses."""
    end = len(text)
    while index < end and text[index].isspace():
        index += 1
    angle = text.startswith("<", index)
    cursor = start = index + int(angle)
    depth = 0
    while cursor < end:
        char = text[cursor]
        if char == "\\" and cursor + 1 < end:
            cursor += 2
            continue
        if angle:
            if char in ">\n":
                break
        elif char.isspace():
            break
        elif char == "(":
            depth += 1
        elif char == ")":
            if not depth:
                break
            depth -= 1
        cursor += 1
    value = _BACKSLASH.sub(r"\1", text[start:cursor])
    if angle and cursor < end and text[cursor] == ">":
        cursor += 1
    return value, cursor


class _Visible(HTMLParser):
    """Keep textual markup for the Markdown pass and collect HTML targets."""

    def __init__(self, reader):
        super().__init__()
        self.reader = reader
        self.hidden = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in _HIDDEN:
            self.hidden.append(tag)
        if self.hidden:
            return
        raw = self.get_starttag_text()
        if _WEB.match(raw, 1) or ("=" not in raw.partition("?")[0] and _path(raw[1:-1])):
            self.parts.append(html.unescape(raw))
            return
        if any(key == "rel" and val and val.lower() in _NAV for key, val in attrs):
            return
        for name, value in attrs:
            if value and (name in _ATTRIBUTE or (tag == "object" and name == "data")):
                self.reader.target(value)
        self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if not self.hidden:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


class _Reader:
    def __init__(self):
        self.refs = set()
        self.words = []

    def target(self, value):
        value = value.strip()
        if value.startswith("?") or value.partition("#")[0] in {"", ".", "..", "/", "./", "../", "//"}:
            return
        if _SCHEME.match(value) and not _WEB.fullmatch(value):
            return
        if "@" in value.partition("/")[0]:
            return
        self.refs.add(value)

    def raw(self, match):
        token = match[0]
        if token.startswith("#") or "." not in token and "/" not in token:
            return token
        bare = token.lstrip("([<{*_\"'“‘（").rstrip(">*_\"'”’")
        value = _trim(bare)
        field = re.match(r"([\w-]+)[:=]", value)
        if field and _FIELD.fullmatch(_words(field[1])):
            value = value[field.end():]
        if _SCHEME.match(value) or "@" in value.partition("/")[0]:
            return " "
        if _path(value):
            self.target(value)
            return " "
        return token

    def url(self, match):
        self.target(_trim(match[0]).rstrip("*"))
        return " "

    def quoted(self, match):
        value = match[1] or match[2]
        if _path(value) and not _SCHEME.match(value):
            self.target(value)
            return " "
        return match[0]

    def structured(self, obj, field=""):
        if isinstance(obj, dict):
            for key, value in obj.items():
                key = _words(key)
                self.words.append(key)
                self.structured(value, key)
        elif isinstance(obj, list):
            for value in obj:
                self.structured(value, field)
        elif isinstance(obj, str):
            if _FIELD.fullmatch(field) and (_path(obj) or _WEB.fullmatch(obj) or _NAMED.fullmatch(obj)
                                           or re.fullmatch(r"[\w.-]+/[^\s]+", obj)):
                self.target(html.unescape(obj))
            else:
                self.document(obj)

    def document(self, text):
        text = _inline("\n".join(_blocks(text)))
        if "<" in text:
            visible = _Visible(self)
            try:
                visible.feed(text)
                visible.close()
                text = "".join(visible.parts)
            except (AssertionError, ValueError):
                text = html.unescape(text)
        else:
            text = html.unescape(text)
        chunks = []
        cursor = 0
        for match in _LINK.finditer(text):
            if match.start() < cursor:
                continue
            before = text[cursor:match.start()]
            label = ""
            if match[0] == "](":
                prefix, bracket, label = before.rpartition("[")
                if bracket and (_path(label) or _WEB.fullmatch(label)):
                    before = prefix
            chunks.append(before)
            dest, cursor = _destination(text, match.end())
            title = _TITLE.match(text, cursor)
            if title:
                cursor = title.end()
            if label.strip().casefold() not in _NAV:
                self.target(dest)
        chunks.append(text[cursor:])
        text = " ".join(chunks)
        text = re.sub(r"[,;](?=https?://)", " ", text, flags=re.I)
        text = _WEB.sub(self.url, text)
        text = _QUOTES.sub(self.quoted, text)
        text = re.sub(r"[,;](?=[\w./-]+\.)", " ", text)
        text = re.sub(r"\S+", self.raw, text)
        self.words.append(_words(text))


def extract(text: str, kind: str) -> dict:
    """Read one decoded research document or license, without following links."""
    rules = {"research": _RESEARCH, "license": _LICENSE}[kind]
    reader = _Reader()
    text = text.lstrip("\ufeff")
    obj = None
    if text.lstrip().startswith(("{", "[")):
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError):
            pass
    if isinstance(obj, (dict, list)):
        reader.structured(obj)
    else:
        reader.document(text)
    content = " ".join(reader.words)
    flags = [label for label, pattern in rules.items() if pattern.search(content)]
    return {"refs": sorted(reader.refs), "flags": sorted(flags)}
