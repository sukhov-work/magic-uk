"""terms / freeze / gloss / brief: vocabulary control.
The glossary is the single source of terminology. It is frozen before translation starts.

Term candidates follow the source language: stop words and word frequencies come from
wordfreq when it knows the language, else from the work's own frequent short words; the
head nouns of two- and three-word terms come from each domain pack's term_heads.<lang>.txt."""
import collections, csv, re, sys, time
from . import common as C
from .lang import source_finder

WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|['’-])*")


def _texts(source):
    if source != "ocr":
        t = (C.SRC / "book.md").read_text(encoding="utf-8")
        return [x for x in re.split(r"\n\s*\n", t) if x.strip()]
    out = []
    for p in C.pages():
        d = C.jload(C.OCR / f"{p}.json", {"lines": []})
        out.append(" ".join(l["t"] for l in d["lines"]))
    return out


def _heads():
    """Head nouns of multi-word terms from the domain packs; empty when no pack has a list."""
    out = set()
    for d in C.domain_packs():
        f = d / f"term_heads.{C.SRC_LANG}.txt"
        if f.exists():
            out.update(w.strip().lower() for w in f.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#"))
    return out


def _frequency(paras):
    """(stop words, zipf frequency function or None) for the source language. wordfreq
    answers an unknown language with a neighbour's data, so only its own languages count;
    without them the stop words are the work's 50 most frequent words of three letters or fewer."""
    lang = C.SRC_LANG.split("-")[0]
    try:
        from wordfreq import available_languages, top_n_list, zipf_frequency
        known = lang in available_languages()
    except ImportError:
        known = False
    if known:
        return set(top_n_list(lang, 100)), lambda w: zipf_frequency(w, lang)
    cnt = collections.Counter(w.lower() for p in paras for w in WORD.findall(p) if len(w) <= 3)
    return {w for w, _ in cnt.most_common(50)}, None


def _title(r):
    return (r.get("pos") or "").strip().lower() == "title"


def finder(r):
    """source_finder of one glossary row: the forms of a title (pos=title) written with capitals match only so."""
    return source_finder(r["source"], case=_title(r))


def main(argv):
    source = "book" if (C.SRC / "book.md").exists() else "ocr"
    if "--source" in argv:
        source = argv[argv.index("--source") + 1]
    paras = _texts(source)
    finders = [finder(r) for r in C.glossary()]
    heads = _heads()
    stop, zipf = _frequency(paras)
    cnt, ctx, kind = collections.Counter(), {}, {}
    def add(term, k, para, pos):
        cnt[term] += 1
        kind[term] = k
        ctx.setdefault(term, para[max(0, pos - 40):pos + 70].replace("\n", " ").replace("\t", " "))
    for para in paras:
        toks = [(m.group(0), m.start()) for m in WORD.finditer(para)]
        n = len(toks)
        i = 0
        while i < n:  # runs of capitalized words: named moves, tricks, people
            j = i
            while j < n and toks[j][0][0].isupper() and len(toks[j][0]) > 1 and j - i < 4:
                j += 1
            if j - i >= 2:
                prev = para[max(0, toks[i][1] - 2):toks[i][1]]
                run = toks[i:j]
                if (i == 0 or prev.strip()[-1:] in ".!?:") and run[0][0].lower() in stop:
                    run = run[1:]
                if len(run) >= 2 and not all(w.isupper() for w, _ in run):
                    add(" ".join(w for w, _ in run), "name", para, run[0][1])
                i = j
            else:
                i += 1
        low = [(w.lower().replace("’", "'"), s) for w, s in toks]
        for k in (2, 3):
            for a in range(n - k + 1):
                g = [w for w, _ in low[a:a + k]]
                if (g[-1] in heads if heads else g[-1] not in stop) and g[0] not in stop and not any(len(w) < 2 for w in g):
                    add(" ".join(g), "ngram", para, low[a][1])
        if zipf:
            for w, s in low:
                if len(w) >= 4 and w.isalpha() and w not in stop and zipf(w) < 3.8:
                    add(w, "word", para, s)
    rows = []
    for term, c in cnt.items():
        k = kind[term]
        if c < {"name": 2, "ngram": 3, "word": 4}[k]:
            continue
        isknown = any((0, len(term)) in find(term) for find in finders)
        rows.append((k, c, term, "Y" if isknown else "N", ctx[term]))
    order = {"name": 0, "ngram": 1, "word": 2}
    rows.sort(key=lambda r: (order[r[0]], -r[1]))
    C.WORK.mkdir(parents=True, exist_ok=True)
    with open(C.WORK / "term_candidates.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["kind", "freq", "term", "in_glossary", "context"])
        w.writerows(rows[:600])
    new = sum(r[3] == "N" for r in rows)
    print(f"TERMS: {len(rows)} candidates from the {'witness' if source == 'ocr' else 'source'} text ({new} not in glossary) -> work/term_candidates.tsv")
    if not zipf:
        print("  no word frequencies for this source language: single rare words are not proposed")
    print("  Decide each real term, add rows to glossary/glossary.csv, then: ./mb freeze")


def gsha():
    return C.sha(C.GLOSSARY) if C.GLOSSARY.exists() else ""


def freeze(argv):
    if not C.GLOSSARY.exists():
        C.GLOSSARY.parent.mkdir(parents=True, exist_ok=True)
        C.GLOSSARY.write_text(",".join(C.GCOLS) + "\n", encoding="utf-8")
        print(f"  {C.rel(C.GLOSSARY)} did not exist: written with the header row only")
    rows = C.glossary()
    problems = []
    seen = {}
    for r in rows:
        if not r["target"]:
            problems.append(f"empty target for {r['source']}")
        for e in r["source"]:
            key = (e.lower(), (r.get("pos") or "").strip())
            if key in seen and seen[key] != r["target"]:
                problems.append(f"'{e}' ({key[1]}) maps to both '{seen[key]}' and '{r['target']}'")
            seen[key] = r["target"]
        for f in r["forbidden"]:
            if f == r["target"] or f in r["alts"]:
                problems.append(f"'{f}' is both allowed and forbidden for {r['source'][0]}")
    for bl in C.blacklist_files():
        for i, line in enumerate(bl.read_text(encoding="utf-8").splitlines()[1:], 2):
            if line.strip() and not line.startswith("#"):
                a = line.split("\t")
                if len(a) != 4:
                    problems.append(f"{C.rel(bl)} line {i}: need 4 tab-separated columns")
                    continue
                try:
                    re.compile(a[0])
                except re.error as e:
                    problems.append(f"{C.rel(bl)} line {i}: bad regex ({e})")
    if problems:
        print("FREEZE FAILED:")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    title = str(C.cfg()["title"] or "").strip()
    if title and not any(_title(r) for r in rows):
        print(f"WARN: profile.yaml sets the title «{title}», and the glossary has no pos=title row. Add the work's own "
              "title as a locked row (pos=title, lock=Y), so it is written one way everywhere.")
    C.jsave(C.STATE / "glossary.lock", {"sha": gsha(), "t": time.time(), "rows": len(rows)})
    low = [r["source"][0] for r in rows if r["conf"] == "low"]
    print(f"GLOSSARY FROZEN: {len(rows)} rows, {len(low)} low-confidence coinages (listed in the final report)")


def unit_rows(uid):
    """Glossary rows whose source term occurs in the unit, with a first-use-in-chapter flag."""
    us = C.units()
    me = next(u for u in us if u["id"] == uid)
    chap = me["title"].split(" > ")[0]
    earlier = " ".join((C.SRC / f"{u['id']}.md").read_text(encoding="utf-8")
                       for u in us[:us.index(me)] if u["title"].split(" > ")[0] == chap)
    src = (C.SRC / f"{uid}.md").read_text(encoding="utf-8")
    out = []
    for r in C.glossary():
        find = finder(r)
        if find(src):
            first = r["conf"] == "low" and r["lock"] != "F" and not find(earlier)
            out.append((r, first))
    return out


def gloss(argv):
    for uid in [a for a in argv if re.fullmatch(r"u\d{3,}", a)]:
        print(_gloss_text(uid))


def _gloss_text(uid):
    lines = ["source | target (use this) | also allowed | never use | note"]
    for r, first in unit_rows(uid):
        alts = ", ".join(r["alts"]) if r["lock"] != "Y" else "-"
        note = (r.get("note") or "").strip()
        if first:
            note = (f"FIRST USE in this chapter: write «{r['target']} ({r['source'][0]})» once. " + note).strip()
        lines.append(f"{' / '.join(r['source'])} | {r['target']} | {alts or '-'} | {', '.join(r['forbidden']) or '-'} | {note}")
    return "\n".join(lines)


def brief(argv):
    """--target-only: no text in the source language, for the editor: no unit title (it comes from the source's
    headings), and no text before the unit while the unit before it has no translation."""
    ids = [a for a in argv if re.fullmatch(r"u\d{3,}", a)]
    us = C.units()
    for uid in ids:
        me = next((u for u in us if u["id"] == uid), None)
        if not me:
            sys.exit(f"unknown unit {uid}")
        title = "" if "--target-only" in argv else f" | {me['title']}"
        print(f"===== UNIT {uid}{title} | pages {me['pages'][0]}-{me['pages'][1]} | {me['words']} words | {me['figs']} figures =====")
        b = C.STATE / "brief.md"
        print("--- BRIEF ---")
        print(b.read_text(encoding="utf-8").strip() if b.exists() else "(none)")
        i = us.index(me)
        prev = us[i - 1]["id"] if i > 0 else ""
        f = C.OUT / f"{prev}.md"
        if prev and not f.exists() and "--target-only" not in argv:
            f = C.SRC / f"{prev}.md"
        if prev and f.exists():
            segs = list(C.segments(f).values())
            tail = " ".join(s for s in segs[-3:] if not s.startswith("[[FIG"))[-600:]
            print(f"--- TEXT JUST BEFORE THIS UNIT (context only, from {f.parent.name}/{f.name}) ---")
            print("…" + tail)
        print("--- GLOSSARY ROWS FOR THIS UNIT (mandatory) ---")
        print(_gloss_text(uid))
        if "--target-only" in argv:
            print(f"--- TARGET: {C.rel(C.OUT / (uid + '.md'))} ---\n")
        else:
            print(f"--- SOURCE: {C.rel(C.SRC / (uid + '.md'))} -> write {C.rel(C.OUT / (uid + '.md'))} ---\n")
