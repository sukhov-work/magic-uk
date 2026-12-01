"""outline / merge: page files -> one source text (src/<source_lang>/book.md) -> translation units with segment IDs.
A merge that changes a unit's source sets its translation aside in out/<target_lang>/stale/; nothing is deleted."""
import re, sys, time
from . import common as C
from .pagecheck import parse_page, btype

END = re.compile(r"[.!?:;\"'”’)\]…]$")


def set_aside(folder, files):
    """Moves each (file, name) whose file exists to folder/stale/<time>/name, a folder no earlier move used, so what a
    worker or a person wrote is kept, never deleted or overwritten. -> that folder, None when nothing was there."""
    have = [(f, n) for f, n in files if f.exists()]
    if not have:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    box, k = folder / "stale" / stamp, 1
    while box.exists():
        box, k = folder / "stale" / f"{stamp}-{k}", k + 1
    box.mkdir(parents=True)
    for f, n in have:
        f.replace(box / n)
    return box


def unit_files(uid):
    """A unit's translation with its markers and waivers, and its notes, each with the name it takes in stale/."""
    return [(C.OUT / f"{uid}{e}", f"{uid}{e}") for e in (".md", ".ok", ".edited", ".reviewed", ".waive")] + \
        [(C.NOTES / f"{uid}.md", f"{uid}.notes.md")]


def _fixes():
    """state/outline_fix.tsv: page<TAB>heading-index<TAB>level (1-4), 0 = demote to bold text, x = drop."""
    fx = {}
    f = C.STATE / "outline_fix.tsv"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            a = line.split("\t")
            if len(a) >= 3 and re.fullmatch(r"p\d{4,}", a[0].strip()):
                fx[(a[0].strip(), int(a[1]))] = a[2].strip()
    return fx


def outline(argv):
    rows = []
    for p in C.pages():
        md = C.TRX / f"{p}.md"
        if not md.exists():
            continue
        _, blocks = parse_page(md)
        k = 0
        for b in blocks:
            t = btype(b)
            if t.startswith("h"):
                k += 1
                rows.append(f"{p}\t{k}\t{t[1]}\t{b.lstrip('#').strip()}")
    (C.WORK / "outline.tsv").write_text("page\tidx\tlevel\ttext\n" + "\n".join(rows) + "\n", encoding="utf-8")
    lv = [r.split("\t")[2] for r in rows]
    print(f"OUTLINE: {len(rows)} headings -> work/outline.tsv  (h1={lv.count('1')} h2={lv.count('2')} h3={lv.count('3')} h4={lv.count('4')})")
    print("  To change a level write state/outline_fix.tsv lines: page<TAB>idx<TAB>level   (0 = make it bold text, x = drop)")


def _page_blocks(p, fx, paged=True):
    """Blocks of one page as dicts, footnote ids made unique, crop refs turned into file refs.
    A born-digital page keeps its note ids (already unique in its document) and its file= figures."""
    hdr, blocks = parse_page(C.TRX / f"{p}.md")
    out, k, nf = [], 0, 0
    for b in blocks:
        t = btype(b)
        if t == "skip":
            continue
        if paged and t != "code":
            b = re.sub(r"\[\^([^\]]+)\]", lambda m: f"[^{p}-{m.group(1)}]", b)
        if t.startswith("h"):
            k += 1
            f = fx.get((p, k))
            text = b.lstrip("#").strip()
            if f == "x":
                continue
            if f == "0":
                t, b = "p", f"**{text}**"
            elif f:
                t, b = "h" + f, "#" * int(f) + " " + text
        if t == "fig" and "file" not in C.parse_fig(b):
            nf += 1
            d = C.parse_fig(b)
            b = f"[[FIG file={p}_f{nf}.jpg | n={d.get('n', '-')} | cap={d.get('cap', '')}]]"
        out.append({"t": t, "b": b, "p": p})
    return hdr or {"starts_mid": False, "ends_mid": False}, out

STEP = re.compile(r"^\*\*(\d{1,2})[.)]?\*\*(?=\s|$)")
OTHER_STEP = re.compile(r"^(?:(\d{1,2})[.)]|\((\d{1,2})\))\s")


def tri(v):
    """auto | on | off from a profile value. A bare on/off in YAML loads as a boolean."""
    if isinstance(v, bool):
        return "on" if v else "off"
    v = str(v or "auto").strip().lower()
    return v if v in ("on", "off") else "auto"


def _near_breaks(entries, paged, k=3):
    """Numbered blocks written as 1. 1) (1) within k blocks of a page break: their order cannot be
    checked like bold step numbers, so they are listed for a reader."""
    out = []
    for (p, _, pb), (q, _, qb) in zip(entries, entries[1:]):
        if pb is None or qb is None or not (paged(p) and paged(q)):
            continue
        for x in pb[-k:] + qb[:k]:
            m = OTHER_STEP.match(x["b"]) if x["t"] in ("p", "list") else None
            if m:
                out.append(f"{x['p']}: near the {p}/{q} page break, step {m.group(1) or m.group(2)} "
                           f"in another notation, check its order: {x['b'][:60]}")
    return out


def _step_no(x):
    if x["t"] != "p":
        return None
    m = STEP.match(x["b"])
    return int(m.group(1)) if m else None


def _split_steps(pb):
    """Blocks before the first numbered step, the step groups [number, blocks], the closing blocks."""
    idx = [i for i, x in enumerate(pb) if _step_no(x) is not None]
    if not idx:
        return pb, [], []
    groups = [[_step_no(pb[a]), pb[a:b]] for a, b in zip(idx, idx[1:] + [len(pb)])]
    last, k = groups[-1][1], 1
    while k < len(last) and last[k]["t"] in ("fig", "note"):
        k += 1
    groups[-1][1] = last[:k]
    return pb[:idx[0]], groups, last[k:]


def _interleave(left, right, mode="auto"):
    """Numbered steps laid out in rows across two facing pages -> one sequence in step order, else None.
    auto: the left page's steps bracket the right page's first step; on: the two ranges overlap."""
    if mode == "off":
        return None
    lpre, lg, lpost = _split_steps(left)
    rpre, rg, rpost = _split_steps(right)
    ln, rn = [g[0] for g in lg], [g[0] for g in rg]
    if not ln or not rn or set(ln) & set(rn) or ln != sorted(ln) or rn != sorted(rn):
        return None
    fit = rn[0] < ln[-1] if mode == "on" else ln[0] < rn[0] < ln[-1]
    if not fit or any(x["t"] in ("h1", "h2") for x in rpre):
        return None
    steps = sorted(lg + rg, key=lambda g: g[0])
    return lpre + rpre + [x for g in steps for x in g[1]] + lpost + rpost


def _join(a, b):
    a, b = a.rstrip(), b.lstrip()
    if a.endswith("-") and b[:1].islower():
        return a[:-1] + b
    return a + " " + b


def main(argv):
    cf = C.cfg()
    C.ensure_dirs()
    missing = [p for p in C.pages() if not C.is_ok(C.TRX / f"{p}.md")]
    if missing and "--allow-missing" not in argv:
        sys.exit(f"ERROR: {len(missing)} pages are not transcribed and checked: {' '.join(missing[:20])}\n"
                 "  finish them, or run ./mb merge --allow-missing to leave them out")
    fx = _fixes()
    info = {x["id"]: x for x in C.jload(C.STATE / "pages.json", [])}
    def paged(p):
        return info.get(p, {}).get("paged", True)
    def fileof(b):
        return info.get(b["p"], {}).get("file")
    mode = tri((cf.get("layout") or {}).get("steps_across_spread"))
    entries = []  # (first page, header, blocks); a spread with interleaved steps becomes one entry
    for p in C.pages():
        if p in missing:
            entries.append((p, None, None))
            continue
        hdr, pb = _page_blocks(p, fx, paged(p))
        entries.append((p, hdr, pb))
    near = _near_breaks(entries, paged)
    i, spreads = 0, 0
    while i < len(entries) - 1:
        (p, hdr, pb), (q, hdr2, pb2) = entries[i], entries[i + 1]
        both = pb is not None and pb2 is not None and paged(p) and paged(q)
        mix = _interleave(pb, pb2, mode) if both else None
        if mix is not None:
            entries[i:i + 2] = [(p, {"starts_mid": hdr["starts_mid"], "ends_mid": hdr2["ends_mid"]}, mix)]
            spreads += 1
        i += 1
    blocks = []
    prev_ends_mid = False
    for p, hdr, pb in entries:
        if pb is None or not paged(p):
            prev_ends_mid = False
            blocks.extend(pb or [])
            continue
        first = next((i for i, x in enumerate(pb) if x["t"] == "p"), None)
        last = next((i for i in range(len(blocks) - 1, -1, -1) if blocks[i]["t"] == "p"), None)
        cont = False
        if first is not None and last is not None and all(x["t"] in ("fig", "note") for x in blocks[last + 1:]) \
                and all(x["t"] in ("fig", "note") for x in pb[:first]) and _step_no(pb[first]) is None \
                and paged(blocks[last]["p"]):
            lt, ft = blocks[last]["b"], pb[first]["b"]
            cont = (prev_ends_mid and hdr["starts_mid"]) or \
                   ((prev_ends_mid or hdr["starts_mid"]) and not END.search(lt) and ft[:1].islower())
        if cont:  # a paragraph runs across the page break: join it, keep figures after it
            blocks[last]["b"] = _join(blocks[last]["b"], pb[first]["b"])
            pb.pop(first)
        blocks.extend(pb)
        prev_ends_mid = hdr["ends_mid"]
    # numbered steps must run 1, 2, 3 ... inside a section; anything else is listed for a look
    prev_n, order_warn, prev_f = None, [], None
    for b in blocks:
        if b["t"] in ("h1", "h2") or fileof(b) != prev_f:
            prev_n, prev_f = None, fileof(b)
        n = _step_no(b)
        if n is None:
            continue
        if n != 1 and (prev_n is None or n != prev_n + 1):
            order_warn.append(f"{b['p']}: {prev_n if prev_n is not None else 'start'} -> {n}")
        prev_n = n
    report = order_warn + near
    (C.WORK / "step_order.txt").write_text("\n".join(report) + ("\n" if report else ""), encoding="utf-8")
    if not blocks:
        sys.exit("ERROR: nothing to merge")
    # ---- split into translation units at headings, and at every file of a tree ----
    tgt, mx = int(cf["unit_target_words"]), int(cf["unit_max_words"])
    units, cur, cw = [], [], 0
    def wc(b):
        return len(b["b"].split())
    def flush():
        nonlocal cur, cw
        if cur:
            units.append(cur)
        cur, cw = [], 0
    for b in blocks:
        t = b["t"]
        if cur and ((fileof(b) != fileof(cur[-1])) or cur[-1]["t"] != "front" and (
                (t == "h1") or (t == "h2" and cw >= 350) or (t in ("h3", "h4") and cw >= tgt)
                or (cw >= mx and t in ("p", "quote", "list", "table")))):
            flush()
        cur.append(b)
        cw += wc(b)
    flush()
    meta, path, book, texts = [], ["", ""], [], {}
    for i, ub in enumerate(units, 1):
        uid = f"u{i:03d}"
        lines, words = [], 0
        if i > 1 and fileof(ub[0]) != fileof(units[i - 2][-1]):
            path = ["", ""]
        start, seen_h1, seen_h2 = list(path), False, False
        for k, b in enumerate(ub, 1):
            if b["t"] == "h1":
                path = [b["b"].lstrip("# ").strip(), ""]
                if not seen_h1 and not seen_h2:
                    start, seen_h1 = list(path), True
            elif b["t"] == "h2":
                path[1] = b["b"].lstrip("# ").strip()
                if not seen_h2:
                    start, seen_h2 = [start[0] if not seen_h1 else path[0], path[1]], True
            lines.append(f"<!-- s:{uid}.{k:03d} -->\n{b['b']}")
            words += wc(b)
        title = " > ".join(x for x in start if x) or "(front matter)"
        texts[uid] = "\n\n".join(lines) + "\n"
        book.append("\n\n".join(b["b"] for b in ub))
        meta.append({"id": uid, "title": title, "pages": [ub[0]["p"], ub[-1]["p"]], "words": words, "segs": len(ub),
                     "figs": sum(b["t"] == "fig" for b in ub)})
        if fileof(ub[0]) is not None:
            meta[-1]["file"] = fileof(ub[0])
    moved, box = _stale(texts)
    for f in C.SRC.glob("u*.md"):
        f.unlink()
    for uid, text in texts.items():
        (C.SRC / f"{uid}.md").write_text(text, encoding="utf-8")
    (C.SRC / "book.md").write_text("\n\n".join(book) + "\n", encoding="utf-8")
    C.jsave(C.STATE / "units.json", meta)
    tw = sum(u["words"] for u in meta)
    print(f"MERGE OK: {len(blocks)} blocks, {tw} words, {len(meta)} units (median {sorted(u['words'] for u in meta)[len(meta) // 2]} words), "
          f"{sum(u['figs'] for u in meta)} figures")
    print(f"  step order: {spreads} facing-page spreads interleaved, {len(order_warn)} breaks in step numbering, "
          f"{len(near)} steps in another notation near page breaks -> work/step_order.txt")
    if missing:
        print(f"  WARN: left out {len(missing)} untranscribed pages")
    if moved:
        print(f"  moved {len(moved)} translations whose source changed or is gone to {C.rel(box)}: "
              f"{' '.join(moved[:20])}; those units are translated again")
    print("  next: ./mb terms  (then finish and freeze the glossary: ./mb freeze)")


def _stale(texts):
    """Units whose source text is not what the last merge wrote (changed, or gone): their translations, markers,
    waivers and notes are set aside, so no old translation of another passage stays under the id.
    -> (unit ids moved, the folder)."""
    ids = {f.stem for d in (C.SRC, C.OUT) for f in d.glob("u*.md") if re.fullmatch(r"u\d{3,}", f.stem)}
    old = {u: (C.SRC / f"{u}.md").read_text(encoding="utf-8") if (C.SRC / f"{u}.md").exists() else None for u in ids}
    gone = sorted((u for u in ids if old[u] != texts.get(u)), key=lambda u: (len(u), u))
    gone = [u for u in gone if any(f.exists() for f, _ in unit_files(u))]
    return gone, set_aside(C.OUT, [x for u in gone for x in unit_files(u)])
