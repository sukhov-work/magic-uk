"""Numbers and figure references the target must keep. Numbers are compared as whole tokens: 15 is not in 150."""
import functools, re
from . import check, load
from .structure import NOTE
from .. import common as C, lang as L

NUM = re.compile(r"\d+(?:[.,]\d+)?")


@functools.lru_cache(maxsize=None)
def number_words():
    """The profile's number_words as numeral -> tuple of words."""
    out = {}
    for k, v in (C.cfg()["number_words"] or {}).items():
        out[str(k)] = tuple([v] if isinstance(v, str) else v or ())
    return out


@check("NUMBER")
def number(x):
    s = x.s
    for fn in load()[1]:
        s = fn(s)
    page = L.refs(C.SRC_LANG)[0]
    s = NOTE.sub(" ", page.sub(" ", s) if page else s)
    t = set(NUM.findall(NOTE.sub(" ", x.t)))
    for n in sorted(set(NUM.findall(s))):
        if n in t or n.replace(".", ",") in t or any(L.term_in(x.toks, w) for w in number_words().get(n, ())):
            continue
        yield ("WARN" if n.isdigit() and int(n) < 10 else "ERROR"), f"{n} is in the source but not in the target"


@check("FIGREF")
def figref(x):
    rx = L.refs(C.SRC_LANG)[1]
    ref = x.u.typo.get("figure_ref") or ""
    for n in sorted(set(rx.findall(x.s))) if rx else ():
        if (not ref or re.search(re.escape(ref), x.t, re.I)) and re.search(rf"(?<!\d){n}(?!\d)", x.t):
            continue
        yield f"reference to figure {n} is missing" + (f" (write «{ref}. {n}»)" if ref else "")
