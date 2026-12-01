"""Structure: the same segments, nothing empty, figures kept, footnotes kept, nothing left untranslated."""
import re
from . import check
from .. import common as C, lang as L

NOTE = re.compile(r"\[\^[^\]]+\]")


@check("SEG_IDS", kind="unit")
def seg_ids(u):
    s, t = u.order
    if s != t:
        miss = [k for k in s if k not in u.T]
        extra = [k for k in t if k not in u.S]
        twice = sorted({k for k in t if t.count(k) > 1})
        yield f"segment ids differ; missing={miss[:6]} extra={extra[:6]}" + (f" repeated={twice[:6]}" if twice else "") \
            + ("" if miss or extra or twice else " (order changed)")


@check("EMPTY", kind="gate")
def empty(x):
    if not x.t.strip():
        x.stop = True
        yield "empty translation"


@check("FIG", kind="gate")
def figure(x):
    fs, ft = C.parse_fig(x.s), C.parse_fig(x.t)
    if not fs:
        if ft:
            yield "figure token appears where the source has none"
        return
    if not ft or ft.get("file") != fs.get("file") or ft.get("n") != fs.get("n"):
        x.stop = True
        yield f"figure token must keep file= and n= exactly: {x.s[:60]}"
        return
    x.s, x.t = fs.get("cap", ""), ft.get("cap", "")
    if x.s.strip() and not x.t.strip():
        yield "caption was dropped"
    x.stop = not x.s.strip()


@check("UNTRANSLATED")
def untranslated(x):
    if x.u.script and len(L.script_words(x.s, x.u.script)) >= 5 and x.s.strip() == x.t.strip():
        x.stop = True
        yield "target equals source"


@check("FOOTNOTE")
def footnote(x):
    if sorted(NOTE.findall(x.s)) != sorted(NOTE.findall(x.t)):
        yield f"footnote markers differ: {NOTE.findall(x.s)} vs {NOTE.findall(x.t)}"


@check("MARKER")
def marker(x):
    if "[[" in x.t and not C.parse_fig(x.raw[1]):
        yield "leftover [[...]] marker"


@check("LEN_RATIO", "WARN")
def len_ratio(x):
    s, t = x.s, x.t
    if len(s) > 80 and not 0.7 <= len(t) / len(s) <= 1.9:
        yield f"target/source length = {len(t) / len(s):.2f}; check for omission or padding"
