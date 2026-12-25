"""The web pages in Italian and Spanish (English is the source text, and the fallback).

The language is the one the person chose in Pineapple Hub (X-Hub-Lang); without a choice, the browser's. The English
text itself is the key of locales/it.json and es.json, so a missing translation simply shows English. The Telegram
bot is not touched: it stays in English.

* Static text of the templates (text between tags, placeholder/title/aria-label/alt/data-confirm attributes and
  confirm('...') messages) is translated when a template is compiled: templates stay plain English HTML.
* Everything else goes through t("... {name}", name=...), in templates _("...") and _n("{n} task", "{n} tasks", n).
* say(message) translates a finished English message (errors and notices made by code shared with the bot): it finds
  the catalogue text it was made from, e.g. "Task #{id} created" for "Task #12 created". A placeholder whose name
  ends in _t is itself looked up in the catalogue.
* locales/same.json lists the texts that are the same in every language.

missing(...) lists what has no translation; the tests keep it empty. The same file is used in several Pineapple apps.
"""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

LANGUAGES = ("en", "it", "es")
DIR = Path(__file__).parent / "locales"


def _load(name: str, empty):
    file = DIR / f"{name}.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else empty


CATALOG: dict[str, dict[str, str]] = {code: _load(code, {}) for code in LANGUAGES if code != "en"}
SAME = set(_load("same", []))
_current: ContextVar[str] = ContextVar("page_language", default="en")

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def choose(hub_language: str | None, accept_language: str | None) -> str:
    """The page language: the hub's choice, else the first language of the browser that we have, else English."""
    if hub_language in LANGUAGES:
        return hub_language
    for part in (accept_language or "").split(","):
        code = part.split(";")[0].strip()[:2].lower()
        if code in LANGUAGES:
            return code
    return "en"


def use(code: str) -> None:
    _current.set(code if code in LANGUAGES else "en")


def lang() -> str:
    return _current.get()


def _lookup(text: str) -> str:
    return CATALOG.get(_current.get(), {}).get(text) or text


def t(text: str, /, **kw) -> str:
    out = _lookup(text)
    return out.format(**kw) if kw else out


def tn(one: str, many: str, n, /, **kw) -> str:
    return t(one if n == 1 else many, n=n, **kw)


def fmt(value, pattern: str) -> str:
    """strftime with translated names (%A %a %B %b)."""
    for code, names, i in (("%A", WEEKDAYS, value.weekday()), ("%a", WEEKDAYS, value.weekday()),
                           ("%B", MONTHS, value.month - 1), ("%b", MONTHS, value.month - 1)):
        if code in pattern:
            name = t(names[i])
            pattern = pattern.replace(code, name if code in ("%A", "%B") else name[:3])
    return value.strftime(pattern)


@lru_cache(maxsize=None)
def _patterns(code: str) -> list[tuple[re.Pattern, str]]:
    found = []
    for key, value in CATALOG.get(code, {}).items():
        if "{" in key:
            parts = re.split(r"\{(\w*)\}", key)
            rx = "".join(re.escape(p) if i % 2 == 0 else f"(?P<{p}>.+?)" for i, p in enumerate(parts))
            if len(re.sub(r"\W", "", "".join(parts[::2]))) >= 3:  # needs some fixed words to recognise it
                found.append((not parts[0], -len("".join(parts[::2])), re.compile(rx, re.S), value))
    return [(rx, value) for _, _, rx, value in sorted(found, key=lambda x: x[:2])]  # a known beginning first, then the longest


_MARK = re.compile(r"^(?:[^\w\s#@'\"“«({¿¡]+\s+)+")  # "❗ ", "• ", "👤 "…


def _say_line(line: str) -> str:
    known = CATALOG.get(_current.get(), {})
    if not line.strip() or not known:
        return line
    if line in known:
        return known[line]
    mark = _MARK.match(line)
    if mark:
        return mark.group(0) + _say_line(line[mark.end():])
    for rx, value in _patterns(_current.get()):
        m = rx.fullmatch(line)
        if m:
            return value.format(**{k: _say_line(v) if k.endswith("_t") else v for k, v in m.groupdict().items()})
    head, colon, rest = line.partition(": ")  # "deadline: Invalid date…"
    if colon and head in known:
        return f"{known[head]}: {_say_line(rest)}"
    return line


def say(message) -> str:
    text = str(message)
    known = CATALOG.get(_current.get(), {})
    return known.get(text) or "\n".join(_say_line(x) for x in text.split("\n"))


# ---------------------------------------------------------------- static HTML text
_ATTR = re.compile(r'\b(placeholder|title|aria-label|alt|data-confirm)="([^"{}<>]*)"')
_CONFIRM = re.compile(r"confirm\('((?:[^'\\{}]|\\.)*)'\)")
_CORE = re.compile(r"^([\W_]*)(.*?)([\W_]*)$", re.S)
_LETTER = re.compile(r"[^\W\d_]")
_TAG_START = re.compile(r"<[A-Za-z/!]")
VERBATIM = ("code", "kbd", "pre")


def split_text(s: str) -> tuple[str, str, str]:
    """'\\n  🍼 Last feed: ' -> ('\\n  🍼 ', 'Last feed', ': ').  The middle part is '' if there is nothing to translate."""
    pre, core, post = _CORE.match(s).groups()
    if core.count("(") > core.count(")") and post.startswith(")"):
        core, post = core + ")", post[1:]
    core = " ".join(core.split())
    if not _LETTER.search(core) or re.fullmatch(r"(&\w+;\s*)+|\w+;", core) or core.startswith(("http", "www.")):
        return s, "", ""
    return pre, core, post


def _text(s):
    pre, core, post = split_text(s)
    return [("lit", pre), ("text", core), ("lit", post)] if core else [("lit", s)]


def _tag(chunk):
    out, pos = [], 0
    for m in sorted([*_ATTR.finditer(chunk), *_CONFIRM.finditer(chunk)], key=lambda m: m.start()):
        if m.start() < pos:
            continue
        if m.re is _ATTR:
            pre, core, post = split_text(m.group(2))
            if not core:
                continue
            out += [("lit", chunk[pos:m.start(2)] + pre), ("text", core), ("lit", post + chunk[m.end(2):m.end()])]
        else:
            out += [("lit", chunk[pos:m.start()] + "confirm("), ("js", re.sub(r"\\(.)", r"\1", m.group(1))), ("lit", ")")]
        pos = m.end()
    return [*out, ("lit", chunk[pos:])]


def pieces(text: str, st: dict | None = None):
    """HTML cut into ("lit", as it is), ("text", to translate) and ("js", a JavaScript string to translate)."""
    st = st if st is not None else {}
    out, i, n = [], 0, len(text)
    while i < n:
        if st.get("raw"):  # inside <script> or <style>
            j = text.lower().find("</" + st["raw"], i)
            if j < 0:
                return [*out, ("lit", text[i:])]
            out.append(("lit", text[i:j]))
            st["raw"], i = None, j
            continue
        if not st.get("tag"):
            m = _TAG_START.search(text, i)
            j = m.start() if m else n
            out += [("lit", text[i:j])] if st.get("verbatim") else _text(text[i:j])
            if not m:
                break
            name = re.match(r"<(/?[A-Za-z0-9]+)", text[j:])
            st.update(tag=True, quote=None, name=name.group(1).lower() if name else "")
            if st["name"].lstrip("/") in VERBATIM:
                st["verbatim"] = not st["name"].startswith("/")
            i = j
            continue
        j = i
        while j < n:  # to the end of the tag, over the quoted values
            c = text[j]
            if st["quote"]:
                st["quote"] = None if c == st["quote"] else st["quote"]
            elif c in "\"'":
                st["quote"] = c
            elif c == ">":
                break
            j += 1
        out += _tag(text[i:j + 1])
        if j < n:
            st["tag"] = False
            if st["name"] in ("script", "style"):
                st["raw"] = st["name"]
        i = j + 1
    return out


def short_day(i: int) -> str:
    """Mon, Tue… (0 = Monday)."""
    return t(WEEKDAYS[i])[:3]


def js(text: str) -> str:
    """A translated JavaScript string, for an HTML attribute."""
    s = t(text).replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ")
    return "'" + s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;") + "'"


def html(text: str) -> str:
    """A piece of our own HTML with its static text translated."""
    return "".join(v if k == "lit" else t(v) if k == "text" else js(v) for k, v in pieces(text))


# ---------------------------------------------------------------- Jinja2
def setup(env) -> None:
    """Makes a Jinja2 environment translate its templates."""
    from jinja2.ext import Extension
    from jinja2.lexer import Token
    from markupsafe import Markup

    class AutoTranslate(Extension):
        def filter_stream(self, stream):
            state: dict = {}
            for tok in stream:
                if tok.type != "data":
                    yield tok
                    continue
                for kind, value in pieces(tok.value, state):
                    if kind == "lit":
                        if value:
                            yield Token(tok.lineno, "data", value)
                        continue
                    for typ, val in (("variable_begin", "{{"), ("name", "_text" if kind == "text" else "_js"),
                                     ("lparen", "("), ("string", value), ("rparen", ")"), ("variable_end", "}}")):
                        yield Token(tok.lineno, typ, val)

    env.add_extension(AutoTranslate)
    env.globals.update(_=t, _n=tn, say=say, dfmt=fmt, page_lang=lang, short_day=short_day, _text=lambda s: Markup(t(s)), _js=lambda s: Markup(js(s)))
    env.filters["say"] = say


# ---------------------------------------------------------------- check
_CALL = re.compile(r"""(?:(?<![\w.])|(?<=i18n\.))(?:_n?|t|tr|tn)\(\s*(['"])((?:(?!\1)[^\\]|\\.)*)\1(?:\s*,\s*(['"])((?:(?!\3)[^\\]|\\.)*)\3(?!\s*:))?""")


def keys(templates=(), sources=(), extra=()) -> dict[str, str]:
    """Every text that needs a translation -> the file it is in."""
    found: dict[str, str] = {}
    for file in [*templates, *sources]:
        src = file.read_text(encoding="utf-8")
        if file in templates:
            state: dict = {}
            for part in re.split(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", src, flags=re.S):
                for kind, value in pieces(part, state):
                    if kind != "lit":
                        found.setdefault(value, file.name)
        for m in _CALL.finditer(src):
            for g in ([2, 4] if m.group(0).lstrip().startswith(("_n(", "tn(", "i18n.tn(")) else [2]):
                if m.group(g):
                    found.setdefault(re.sub(r"\\(.)", r"\1", m.group(g)), file.name)
    for text in [*extra, *WEEKDAYS, *MONTHS]:
        found.setdefault(text, "")
    return found


def missing(templates=(), sources=(), extra=()) -> list[str]:
    """Texts without a translation, and translations whose {placeholders}, quotes or tags do not match."""
    wanted = keys(templates, sources, extra)
    fields = lambda s: sorted(re.findall(r"\{\w*\}", s))  # noqa: E731
    problems = []
    for code, catalog in CATALOG.items():
        problems += [f"{code}: no translation of {k!r} ({where})" for k, where in wanted.items() if k not in catalog and k not in SAME]
        problems += [f"{code}: check {k!r} -> {v!r}" for k, v in catalog.items()
                     if set(fields(k)) != set(fields(v)) or ('"' in v and '"' not in k) or ("<" in v and "<" not in k)]
    return problems


def messages(sources, calls) -> dict[str, str]:
    """The finished messages given to these functions or exceptions ("msg": to a variable called msg, "return":
    returned), with X1, X2… for the values -> file:line."""
    import ast

    found: dict[str, str] = {}
    for file in sources:
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and (getattr(node.func, "id", None) or getattr(node.func, "attr", None)) in calls:
                todo = [*node.args, *[k.value for k in node.keywords]]
            elif isinstance(node, (ast.Assign, ast.AugAssign)) and "msg" in calls:  # msg = "..." and msg += "..."
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                todo = [node.value] if getattr(targets[0], "id", "") == "msg" else []
            elif isinstance(node, ast.Return) and "return" in calls:
                todo = [node.value]
            else:
                continue
            while todo:
                arg = todo.pop()
                if isinstance(arg, ast.IfExp):
                    todo += [arg.body, arg.orelse]
                    continue
                if isinstance(arg, ast.JoinedStr):
                    text = "".join(str(v.value) if isinstance(v, ast.Constant) else f"X{i}" for i, v in enumerate(arg.values))
                elif isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    text = arg.value
                else:
                    continue
                if " " in re.sub(r"X\d+", "", text).strip() and not text.startswith("/"):
                    found.setdefault(text, f"{file.name}:{node.lineno}")
    return found


def unsaid(sources, calls) -> list[str]:
    """Messages that say() would leave in English."""
    problems, before = [], lang()
    for code in CATALOG:
        use(code)
        problems += [f"{code}: say() does not know {text!r} ({where})" for text, where in messages(sources, calls).items()
                     if say(text) == text and text not in SAME and len(re.sub(r"X\d+|\W", "", text)) >= 3]
    use(before)
    return problems
