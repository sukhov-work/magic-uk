"""The check registry. A check declares a code, a severity, what it needs (nothing,
`lang:<pack>` or `domain:<pack>`) and its kind: `unit` reads the whole unit, `gate` runs
first on a segment and narrows it to what is translated (a figure caption, text without
code or placeholders), `seg` runs after the gates, in registry order. Any check may set
`stop` to skip the rest of the segment. A check yields a detail, (severity, detail) or
(severity, code, detail).

Language packs register their checks in lang.py, domain packs in checks.py. `mask`
registers a function that blanks notation in the source before the number check.
A waiver never silences a code in NO_WAIVER: segments, figures and markers follow the source."""
import collections, functools, importlib
from .. import common as C, lang as L, terms

BUILTIN = ("structure", "protect", "numbers", "script", "glossary", "style")
NO_WAIVER = ("SEG_IDS", "EMPTY", "FIG", "MARKER", "UNTRANSLATED", "NO_TARGET")
Check = collections.namedtuple("Check", "code sev needs kind fn")
REGISTRY, MASKS = [], []


def check(code, sev="ERROR", needs="", kind="seg"):
    def reg(fn):
        REGISTRY.append(Check(code, sev, needs, kind, fn))
        return fn
    return reg


def mask(needs=""):
    def reg(fn):
        MASKS.append((needs, fn))
        return fn
    return reg


def applies(needs):
    kind, _, name = needs.partition(":")
    if kind == "lang":
        return C.lang_pack().name == name
    if kind == "domain":
        return name in [d.name for d in C.domain_packs()]
    return True


@functools.lru_cache(maxsize=None)
def load():
    """(checks, masks) that apply to this work: the built-in ones, the language pack's, each domain pack's."""
    for m in BUILTIN:
        importlib.import_module(f"{__name__}.{m}")
    L.pack(C.TGT_LANG)
    for d in C.domain_packs():
        L.module(f"domain/{d.name}/checks.py")
    return [c for c in REGISTRY if applies(c.needs)], [fn for n, fn in MASKS if applies(n)]


class Unit:
    """What the checks of one unit read. S and T are (segment id, block) pairs in file order; `order` keeps their id
    sequences, a repeated id included, and S and T become id -> block."""

    def __init__(self, uid, S, T, G, BL, DNT):
        self.order = [k for k, _ in S], [k for k, _ in T]
        self.uid, self.S, self.T, self.G, self.bl = uid, dict(S), dict(T), G, BL
        self.typo = C.typography()
        self.script = L.script("\n".join(self.S.values()))
        words = lambda text: {w.lower() for w in L.script_words(text, self.script)} if self.script else set()
        self.dnt = words(DNT)
        self.gl_words = set().union(*(words(e) for r in G for e in r["source"]))
        self.pats = [(r, terms.finder(r)) for r in G]
        self.usage = collections.defaultdict(collections.Counter)


class Seg:
    """One segment pair. `raw` keeps it as written; the gates narrow s and t."""

    def __init__(self, u, sid, s, t):
        self.u, self.sid, self.s, self.t, self.raw, self.stop = u, sid, s, t, (s, t), False

    @functools.cached_property
    def toks(self):
        return L.tokens(self.t)


def _out(c, res):
    for r in res or ():
        if isinstance(r, str):
            yield c.sev, c.code, r
        elif len(r) == 2:
            yield r[0], c.code, r[1]
        else:
            yield r


def run(u):
    """Issues of one unit: (severity, code, segment or unit id, detail)."""
    chks, _ = load()
    out = [(sev, code, u.uid, d) for c in chks if c.kind == "unit" for sev, code, d in _out(c, c.fn(u))]
    for sid, s in u.S.items():
        if u.T.get(sid) is None:
            continue
        x = Seg(u, sid, s, u.T[sid])
        for kind in ("gate", "seg"):
            for c in chks:
                if c.kind == kind and not x.stop:
                    out += [(sev, code, sid, d) for sev, code, d in _out(c, c.fn(x))]
    return out
