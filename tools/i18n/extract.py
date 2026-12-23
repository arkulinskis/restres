"""Every English text the staff screens can show -> tools/i18n/strings.json (sorted list). "%s", "%d", {name} become {0}, {1}...

    python -I tools/i18n/extract.py            rewrite strings.json, say what is new since the last translation
Sources: the templates (text, placeholders, tooltips, labels), string constants in the client's Python, the engines'
JavaScript, and the server's messages. Guest pages are not here: they have their own dictionaries (client_code/i18n.py...).
"""
import ast
import html
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
C, S = ROOT / "client_code", ROOT / "server_code"
SKIP_C = {"i18n.py", "gift_i18n.py", "ticket_i18n.py", "howto_content.py", "session_guard.py", "legal.py"}
SKIP_PAGES = {"Book", "Manage", "Offer", "GuestMenu", "GiftShop", "GiftView", "EventShop", "TicketView", "Admin", "HowTo"}
SERVER = ["Portal", "Booking", "Guests", "Billing", "Waitlist", "Board", "GiftCards", "Tickets", "Special", "Menu", "MenuDesign", "Site", "Media", "Events", "Remind",
          "Insights", "common", "Accounts", "Auto", "Sms", "Public", "OldImport", "Gallery", "Exports", "legal_server"]
CODE = {"PermissionDenied", "AuthenticationFailed", "en-GB", "Escape", "Enter", "ArrowUp", "ArrowDown", "AbortError", "{0}{1} · {2} · PlanPlate"}
out: dict = {}   # text -> the file it came from, in reading order (translators see the neighbours)
src = [""]


def norm(s):
    s = html.unescape(s)
    n = [0]

    def num(m):
        n[0] += 1
        return "{%d}" % (n[0] - 1)
    s = re.sub(r"%0?\d*(?:\.\d+)?[sdif]|\{\w*\}", num, s).replace("%%", "%")
    return re.sub(r"\s+", " ", s).strip()


def add(s, loose=False):
    s = norm(s)
    words = re.sub(r"\{\d\}", "", s)
    if not re.search(r"[A-Za-z]{2}", words) or len(s) > 900:
        return
    if re.search(r"https?://|^[#./]|</|=\"|;\s*$|^[a-z0-9_\-:. ]+$|\$\{|function|^[\w-]+\.[\w.]+$|[{}]\s*[a-z-]+:|^--|_|^[A-Z0-9 ]+$", s) and not loose:
        return
    if s in CODE or s.startswith(("input, textarea", "autoplay;", "Inter, ", "Georgia, ", "translateX")):
        return
    if re.fullmatch(r"[A-Z][a-z]+/[A-Z]\w+(/\w+)?|[a-z]+[A-Z]\w*|#?[A-Fa-f0-9]{6}", s):  # time zones, dictionary keys, colours
        return
    out.setdefault(s, src[0])


def template(p):
    src[0] = p.parent.name
    t = p.read_text(encoding="utf-8")
    t = re.sub(r"(?s)^---.*?\n---\n", "", t)
    t = re.sub(r"(?s)<(style|script|svg)\b.*?</\1>", " ", t)
    for m in re.finditer(r"""(?:prop:(?:text|placeholder|tooltip|title)|placeholder|aria-label|title|alt)=("([^"]*)"|'([^']*)')""", t):
        add(m.group(2) if m.group(2) is not None else m.group(3), True)
    for m in re.finditer(r"prop:items='([^']*)'", t):
        for pair in json.loads(html.unescape(m.group(1))):
            add(pair[0] if isinstance(pair, list) else pair, True)
    for x in re.split(r"<[^>]+>", t):
        add(x, True)


def docstrings(tree):
    ids = set()
    for n in ast.walk(tree):
        body = getattr(n, "body", None)
        if isinstance(body, list):
            for x in body:
                if isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant):
                    ids.add(id(x.value))
    return ids


def python(p, server=False):
    src[0] = p.parent.name if p.name == "__init__.py" else p.stem
    tree = ast.parse(p.read_text(encoding="utf-8"))
    skip = docstrings(tree)
    for n in ast.walk(tree):  # print("...") is for the log, d["key"] and comparisons are code
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("print", "handle", "getattr"):
            skip |= {id(x) for x in ast.walk(n)}
        if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) in ("plural", "_plural"):
            words = [a.value for a in n.args[1:] if isinstance(a, ast.Constant)]
            if words:
                add("%s " + words[0], True)
                add("%s " + (words[1] if len(words) > 1 else words[0] + "s"), True)
                skip |= {id(x) for x in n.args}
        if isinstance(n, (ast.Subscript,)):
            skip |= {id(x) for x in ast.walk(n.slice)}
        if isinstance(n, ast.Dict):
            keys = [k.value if isinstance(k, ast.Constant) else None for k in n.keys]
            if any(k in ("fr", "lv") for k in keys):  # already in the guest's language
                skip |= {id(x) for x in ast.walk(n)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
            s = n.value
            if server and not (re.match(r"[A-Z“]", s.strip()) and (" " in s.strip() or s.strip().endswith("."))):
                continue
            if not server and not re.search(r"[A-Z]| ", s.strip()):
                continue
            add(s)


def script(p):
    src[0] = p.stem
    t = re.sub(r"(?m)^\s*//.*$|(?s:/\*.*?\*/)", "", p.read_text(encoding="utf-8"))
    for m in re.finditer(r"""'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|>([^<>'"`]+)<""", t):
        s = (m.group(1) or m.group(2) or m.group(3) or "").replace("\\'", "'")
        if re.match(r"[A-Z][a-z]+", s.strip()) and not re.search(r"[<>=;{}()\[\]]", s):
            add(s)


for p in C.rglob("form_template.html"):
    if p.parent.name not in SKIP_PAGES:
        template(p)
for p in C.rglob("*.py"):
    if p.name not in SKIP_C and p.parent.name not in SKIP_PAGES:
        python(p)
for name in SERVER:
    if (S / (name + ".py")).exists():
        python(S / (name + ".py"), True)
for n in ("pp-timeline.js", "pp-floor.js", "pp-kit.js", "app-kit.js", "pp-menucard.js"):
    script(ROOT / "theme" / "assets" / n)
here = pathlib.Path(__file__).parent
(here / "strings.json").write_bytes(json.dumps([[f, t] for t, f in out.items()], ensure_ascii=False, indent=0).encode("utf-8"))
print(len(out), "texts,", sum(len(x.split()) for x in out), "words")
for lang in ("fr", "lv", "ru"):
    f = here / (lang + ".json")
    if f.exists():
        have = json.loads(f.read_text(encoding="utf-8"))
        missing = [t for t in out if t not in have]
        print(lang, len(have), "translated,", len(missing), "missing", missing[:20])
