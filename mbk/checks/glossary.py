"""Terminology: every glossary term found in the source appears in the target in an allowed
rendering, matched by word form; forbidden and locked-out renderings are errors."""
import collections
from . import check
from .. import common as C, lang as L, terms


@check("FIRST_USE", "WARN", kind="unit")
def first_use(u):
    first = {r["source"][0] for r, f in terms.unit_rows(u.uid) if f} if C.units() else set()
    full = "\n".join(u.T.values()).lower()
    for term in sorted(first):
        if term.lower() not in full:
            yield f"give the source term once in parentheses for '{term}' (first use in this chapter)"


def _hits(x):
    """Glossary rows found in the source segment; the longest term wins, so «face down» does not also count as «face»."""
    pats = x.u.pats
    spans = sorted(((a, b, i) for i, (r, find) in enumerate(pats) for a, b in find(x.s)), key=lambda z: z[0] - z[1])
    taken, idx = [], set()
    for a, b, i in spans:
        if any(a >= ta and b <= tb and i != ti and (b - a) < (tb - ta) for ta, tb, ti in taken):
            continue
        taken.append((a, b, i))
        idx.add(i)
    return [pats[i][0] for i in sorted(idx)]


@check("TERM_MISSING", "WARN")
def glossary_terms(x):
    hit, toks = _hits(x), x.toks
    groups = collections.defaultdict(list)
    for r in hit:
        groups[r["source"][0].lower()].append(r)
    seen = set()
    for r in hit:
        for f in r["forbidden"]:
            if f not in seen and L.term_in(toks, f):
                seen.add(f)
                yield "ERROR", "FORBIDDEN_TERM", f"'{f}' is forbidden for '{r['source'][0]}'; use '{r['target']}'"
    for key, rows in groups.items():
        same = [r for r in hit if set(v.lower() for v in r["source"]) & set(v.lower() for v in rows[0]["source"])]
        if all(r["lock"] == "F" for r in same):
            continue
        ok = next((v for r in same for v in [r["target"]] + (r["alts"] if r["lock"] != "Y" else []) if L.term_in(toks, v)), None)
        if ok:
            x.u.usage[key][ok] += 1
            continue
        locked = next((a for r in same if r["lock"] == "Y" for a in r["alts"] if L.term_in(toks, a)), None)
        if locked:
            yield "ERROR", "LOCKED_TERM", f"'{locked}' used for '{key}', but the term is locked to '{same[0]['target']}'"
        else:
            yield f"'{key}' is in the source; expected '{same[0]['target']}' in the target"
