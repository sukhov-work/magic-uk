"""Script and typography of the target, as the language pack's typography.yaml sets them:
words left in the source script, straight quotes, a hyphen used as a dash."""
import re
from . import check
from .. import lang as L

LEFTOVER_SKIP = re.compile(r"\*[^*\n]+\*|\]\([^)]*\)|\[\^[^\]]+\]")


@check("LATIN", "WARN")
def leftover_script(x):
    u, tgt = x.u, x.u.typo.get("script") or ""
    if not (u.script and tgt) or u.script == tgt:
        return
    name = L.SCRIPTS[u.script][0]
    words = [w for w in L.script_words(LEFTOVER_SKIP.sub(" ", x.t), u.script)
             if w.lower() not in u.dnt and w.lower() not in u.gl_words]
    if words:
        yield "WARN", name, f"untranslated {name.capitalize()}-script words: " + " ".join(words[:8])


@check("QUOTES", "WARN")
def quotes(x):
    q = x.u.typo.get("quotes") or []
    if q and '"' not in q and '"' in x.t:
        yield 'straight " quotes; use ' + " and ".join(f"{a}…{b}" for a, b in zip(q[::2], q[1::2]))


@check("DASH", "WARN")
def dash(x):
    d = x.u.typo.get("dash") or ""
    if d and re.search(r"\S - \S", x.t):
        yield f"hyphen used as a dash; use {d}"
