"""PDF with a text layer. The layer is the witness, in the shape the OCR writes. A simple page
(one column, no figures or boxes, clean text, no small print) is written from the layer and done;
any other page is rendered with views and figure candidates and left to the transcribe stage.
transcribe: on sends every page to the workers; off writes every page from the layer, raster
images included. The choice for each page is in work/pages.tsv."""
import ctypes, functools, re, statistics, sys
from .. import common as C, ingest as S
from ..merge import END, tri
from ..pagecheck import WORD
from . import accept, page_text, renumber, same_pages
from .scan_pdf import is_pdf, open_pdf

TYPES = ("text-pdf",)
SOFT = "￾­\u0002"
LIG = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})
BULLET = re.compile(r"^[•◦▪‣∙●○■□➢►-]\s+")
NUMBERED = re.compile(r"^(\d{1,3}[.)]|\(\d{1,3}\))\s")
FOLIO = re.compile(r"^[\s.–—-]*(\d{1,4}|(?=[ivxlcdm])m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3}))[\s.–—-]*$", re.I)
BAND = 0.08


def sample(n, k=8):
    """Up to k page indexes spread evenly over n pages."""
    return list(range(n)) if n <= k else sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def detect(path):
    """A PDF whose sampled pages mostly carry text that is not laid over a full-page image."""
    if not is_pdf(path):
        return False
    import pypdfium2 as pdfium
    try:
        doc = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError:
        return False
    idx = sample(len(doc))
    good = 0
    for i in idx:
        pg = look(doc[i])
        good += sum(l["n"] for l in pg["lines"]) >= 40 and pg["cover"] < 0.85
    return good * 2 > len(idx)


@functools.lru_cache(maxsize=None)
def vocab(lang):
    """The wordfreq list for a language code, or '' when wordfreq does not know it."""
    try:
        import wordfreq
        code = str(lang).lower().split("-")[0]
        return code if code in wordfreq.available_languages() else ""
    except Exception:
        return ""


@functools.lru_cache(maxsize=200000)
def known(w, lang):
    import wordfreq
    return wordfreq.zipf_frequency(w, lang) > 0


def known_share(text, lang):
    """Share of the words of text that the language's word list knows; None without a list."""
    v = vocab(lang)
    toks = [w for w in WORD.findall(text.lower()) if len(w) >= 2]
    if not v or not toks:
        return None
    return round(sum(known(w, v) for w in toks) / len(toks), 3)


def _font_name(tp, i):
    import pypdfium2.raw as R
    n = R.FPDFText_GetFontInfo(tp.raw, i, None, 0, None)
    if n <= 0:
        return ""
    buf = ctypes.create_string_buffer(n)
    R.FPDFText_GetFontInfo(tp.raw, i, buf, n, None)
    return buf.value.decode("utf-8", "replace").lower()


def _chars(tp):
    import pypdfium2.raw as R
    out = []
    for i in range(tp.count_chars()):
        u = R.FPDFText_GetUnicode(tp.raw, i)
        ch = chr(u) if 0 < u < 0x110000 else "�"
        if R.FPDFText_HasUnicodeMapError(tp.raw, i) == 1:
            ch = "�"
        l, b, r, t = tp.get_charbox(i)
        out.append((ch, l, b, r, t, R.FPDFText_GetFontSize(tp.raw, i), R.FPDFText_GetFontWeight(tp.raw, i), i))
    return out


def _pieces(cs):
    """Characters -> (pieces of lines, split at a gap?). A piece ends at a line break, a baseline
    jump or a step back; a gap wider than one and a half font sizes splits it too."""
    out, cur, last, gap = [], [], None, False
    for c in cs:
        ch, l, b, r, t, size = c[:6]
        if ch in "\r\n":
            if cur:
                out.append((cur, gap))
            cur, last, gap = [], None, False
            continue
        if ch.isspace():
            if cur:
                cur.append(c)
            continue
        if last is not None:
            s = max(size, last[5], 1.0)
            jump = abs((b + t) / 2 - (last[2] + last[4]) / 2) > 0.6 * s
            wide = l - last[3] > 1.5 * s
            if jump or l < last[1] - s or wide:
                out.append((cur, gap))
                cur, gap = [], wide and not jump
        cur.append(c)
        last = c
    if cur:
        out.append((cur, gap))
    return [(x, g) for x, g in out if any(not c[0].isspace() for c in x)]


def _line(seg, gap, tp, X0, Y1):
    ink = [c for c in seg if not c[0].isspace()]
    raw = "".join(c[0] for c in seg).strip()
    text = re.sub(r"\s+", " ", re.sub(f"[{SOFT}]", "", raw).translate(LIG)).strip()
    l, b = min(c[1] for c in ink), min(c[2] for c in ink)
    r, t = max(c[3] for c in ink), max(c[4] for c in ink)
    size = statistics.median(c[5] for c in ink)
    weight = statistics.median(c[6] for c in ink)
    name = _font_name(tp, ink[0][7])
    bad = sum(c[0] == "�" or 0xE000 <= ord(c[0]) <= 0xF8FF or ord(c[0]) < 32 for c in ink if c[0] not in SOFT)
    return {"t": text, "x0": l - X0, "y0": Y1 - t, "x1": r - X0, "y1": Y1 - b, "pb": [l, b, r, t],
            "size": round(size, 1), "bold": weight >= 600 or any(k in name for k in ("bold", "black", "heavy")),
            "hy": raw[-1:] in SOFT, "gap": gap, "n": len(ink), "bad": bad}


def look(page):
    """Text layer and drawn objects of one page. Boxes are in points from the top-left of the crop
    box; 'pb' keeps PDF coordinates for rendering."""
    import pypdfium2.raw as R
    X0, Yb, X1, Y1 = page.get_cropbox()
    W, H = X1 - X0, Y1 - Yb
    tp = page.get_textpage()
    lines = [x for x in (_line(seg, g, tp, X0, Y1) for seg, g in _pieces(_chars(tp))) if x["t"]]
    imgs, marks, big, rules, cover = [], 0, 0, 0, 0.0
    kinds = (R.FPDF_PAGEOBJ_IMAGE, R.FPDF_PAGEOBJ_PATH, R.FPDF_PAGEOBJ_SHADING)
    for o in page.get_objects(filter=kinds):
        l, b, r, t = o.get_bounds()
        w, h, a = r - l, t - b, (r - l) * (t - b) / max(1.0, W * H)
        if o.type == R.FPDF_PAGEOBJ_IMAGE:
            cover = max(cover, a)
            if w >= 2 and h >= 2:
                imgs.append({"b": [l - X0, Y1 - t, r - X0, Y1 - b], "pb": [l, b, r, t], "obj": o})
        elif min(w, h) <= 2.5 and max(w, h) >= 20:
            rules += 1
        else:
            marks += 1
            big += a >= 0.002
    return {"w": W, "h": H, "rot": page.get_rotation(), "lines": lines, "images": imgs,
            "marks": marks, "big": big, "rules": rules, "cover": round(cover, 3)}


def _key(t):
    return re.sub(r"\d+", "#", t.lower()).strip()


def furniture(pages):
    """Mark running headers, footers and page numbers: lines in the top or bottom band that are a
    folio, or that come back on several pages. Sets 'printed' from the folio."""
    need = 3 if len(pages) >= 6 else 2
    seen = {}
    for pg in pages:
        for l in pg["lines"]:
            l["band"] = l["y1"] <= BAND * pg["h"] or l["y0"] >= (1 - BAND) * pg["h"]
            if l["band"]:
                seen[_key(l["t"])] = seen.get(_key(l["t"]), 0) + 1
    for pg in pages:
        pg["printed"] = "-"
        for l in pg["lines"]:
            folio = FOLIO.match(l["t"]) if l["band"] else None
            l["furn"] = l["band"] and (bool(folio) or seen[_key(l["t"])] >= need)
            if folio:
                pg["printed"] = folio.group(1)


def body_size(pages):
    """Font size of running text: the size carrying the most characters."""
    tally = {}
    for pg in pages:
        for l in pg["lines"]:
            if not l["furn"]:
                tally[l["size"]] = tally.get(l["size"], 0) + l["n"]
    return max(tally, key=tally.get) if tally else 10.0


def columns(body):
    """1 for a single column; otherwise 1 + the vertical gutters that most lines keep clear of."""
    if len(body) < 6:
        return 1
    L, R = min(l["x0"] for l in body), max(l["x1"] for l in body)
    n, gutters, prev = len(body), 0, False
    for k in range(8, 33):
        x = L + (R - L) * k / 40
        cross = sum(l["x0"] < x < l["x1"] for l in body)
        left = sum(l["x1"] <= x for l in body)
        right = sum(l["x0"] >= x for l in body)
        hit = cross <= max(1, 0.05 * n) and left >= 0.2 * n and right >= 0.2 * n
        gutters += hit and not prev
        prev = hit
    return 1 + gutters


def side_rows(body):
    """Rows that hold more than one piece of text side by side (columns, a table, a drop cap)."""
    rows = []
    for l in sorted(body, key=lambda l: l["y0"]):
        if rows and l["y0"] < rows[-1][0] - 0.5 * (l["y1"] - l["y0"]):
            rows[-1] = [max(rows[-1][0], l["y1"]), rows[-1][1] + 1]
        else:
            rows.append([l["y1"], 1])
    return sum(n > 1 for _, n in rows)


def measure(pg, size, lang):
    body = [l for l in pg["lines"] if not l["furn"]]
    text = " ".join(l["t"] for l in body)
    nch = sum(l["n"] for l in body)
    pg.update(body=body, cols=columns(body), side=side_rows(body),
              small=sum(1 for l in body if l["size"] < 0.9 * size and l["n"] >= 3),
              words=len(text.split()), clean=known_share(text, lang),
              bad=round(sum(l["bad"] for l in body) / nch, 4) if nch else 0.0)
    return pg


def survey(doc, idxs, lang):
    """Every listed page looked at, furniture marked, measured -> (pages, body font size)."""
    pages = [look(doc[i]) for i in idxs]
    furniture(pages)
    size = body_size(pages)
    return [measure(pg, size, lang) for pg in pages], size


def judge(pg):
    """Why the page needs a worker, or '' when its layer can be written as it is."""
    if pg["cover"] >= 0.85:
        return "scanned page under the text layer"
    if pg["rot"]:
        return f"page rotated {pg['rot']}"
    if pg["images"]:
        return f"{len(pg['images'])} images"
    if pg["big"] or pg["marks"] >= 3:
        return f"{pg['marks']} drawn shapes (drawings, boxes or outlined text)"
    if pg["rules"] >= 6:
        return "rules or a table"
    if pg["cols"] >= 2:
        return f"{pg['cols']} columns"
    if pg["side"] >= 2:
        return f"text side by side on {pg['side']} rows (columns or a table)"
    if pg["small"]:
        return f"{pg['small']} lines of small print (notes or captions)"
    if pg["bad"] > 0.005:
        return f"unmapped characters ({pg['bad']:.1%})"
    if pg["clean"] is not None and pg["clean"] < 0.88 and pg["words"] >= 20:
        return f"text not clean (known words {pg['clean']:.0%})"
    return ""


def decide(pg, how):
    """-> ('layer' | 'transcribe', reason)."""
    if how == "on":
        return "transcribe", "transcribe=on"
    if how == "off":
        return "layer", "transcribe=off"
    why = judge(pg)
    return ("transcribe", why) if why else ("layer", "simple")


def _esc(s):
    s = re.sub(r"([\\*_`\[\]<])", r"\\\1", s)
    return "\\" + s if re.match(r"^(#|>|\||\+ |- |\d+[.)] )", s) else s


def _kind(l, size):
    r = l["size"] / size
    if r >= 1.12:
        return "h1" if r >= 1.6 else "h2" if r >= 1.3 else "h3"
    if BULLET.match(l["t"]) or NUMBERED.match(l["t"]):
        return "item"
    return "bold" if l["bold"] and len(l["t"].split()) <= 12 else "p"


def _joined(ls, lang):
    out = ""
    for prev, l in zip([None] + ls, ls):
        t = l["t"]
        if prev is None:
            out = t
        elif prev["hy"]:
            out += t
        elif out.endswith("-") and t[:1].islower() and vocab(lang):
            a, b = WORD.findall(out)[-1:] or [""], WORD.findall(t)[:1] or [""]
            out = out[:-1] + t if known((a[0] + b[0]).lower(), vocab(lang)) else out + t
        else:
            out += " " + t
    return out


def blocks(pg, size, lang, figs=()):
    """Body lines of a simple page (and figure lines placed by height) -> (Markdown blocks,
    starts_mid, ends_mid)."""
    rows = sorted(pg["body"], key=lambda l: (round(l["y0"]), l["x0"]))
    L = min((l["x0"] for l in rows), default=0)
    R = max((l["x1"] for l in rows), default=0)
    groups = []
    for l in rows:
        k = _kind(l, size)
        g = groups[-1] if groups else None
        p = g["lines"][-1] if g else None
        ind = l["x0"] > L + 0.8 * l["size"]
        new = (g is None or k != g["k"] and not (g["k"] == "item" and k in ("p", "bold") and ind)
               or k == "item" or l["y0"] - p["y1"] > 0.8 * size
               or (k in ("p", "bold") and ind and p["x0"] <= L + 0.8 * p["size"] and g["k"] != "item")
               or (p["x1"] < R - 2 * size and END.search(p["t"]) and g["k"] in ("p", "bold")))
        if new:
            groups.append({"k": k, "lines": [l], "y": l["y0"]})
        else:
            g["lines"].append(l)
    out = []
    for g in groups:
        text = _joined(g["lines"], lang)
        k = g["k"]
        if k == "bold" and len(g["lines"]) == 1 and not END.search(text):
            k = "h4"
        if k.startswith("h"):
            b = "#" * int(k[1]) + " " + _esc(text)
        elif k == "item":
            m = BULLET.match(text)
            b = "- " + _esc(text[m.end():]) if m else NUMBERED.match(text).group(0) + _esc(text[NUMBERED.match(text).end():])
        else:
            b = _esc(text)
        out.append((g["y"], k, b, g["lines"][0]))
    out += [(y, "fig", f, None) for y, f in figs]
    out.sort(key=lambda x: x[0])
    first = out[0] if out else None
    flat = bool(first and first[1] in ("p", "bold") and first[3]["x0"] <= L + 0.5 * size)
    indents = any(g["k"] == "p" and g["lines"][0]["x0"] > L + 0.8 * size for g in groups[1:])
    starts = "yes" if flat and (indents or first[2][:1].islower()) else "maybe" if flat else "no"
    return [x[2] for x in out], starts, bool(out and out[-1][1] in ("p", "bold") and open_end(rows, size))


def open_end(rows, size):
    """The last line of the page leaves its paragraph open: no closing punctuation, or a full justified line."""
    if not rows:
        return False
    last = max(rows, key=lambda l: (l["y0"], l["x0"]))
    return not END.search(last["t"]) or last["x1"] >= max(l["x1"] for l in rows) - 0.5 * size


def witness(p, w, h, items):
    """The text layer as an OCR witness: lines with pixel boxes and confidence."""
    lines = [{"t": l["t"], "c": round(1 - l["bad"] / max(1, l["n"]), 3), "b": [round(v) for v in box]} for l, box in items]
    C.jsave(C.OCR / f"{p}.json", {"w": round(w), "h": round(h), "lines": lines})


def _render(job):
    """Render one page for a worker and write its witness in the image's pixels."""
    pdf, idx, p, cf = job
    import cv2, pypdfium2 as pdfium
    page = pdfium.PdfDocument(pdf)[idx]
    bm, img = S.raster(page, S.scale(cf, *page.get_size()))
    pc = bm.get_posconv(page)
    cv2.imwrite(str(C.CLEAN / f"{p}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    pg = look(page)
    def px(pb):
        (ax, ay), (bx, by) = pc.to_bitmap(pb[0], pb[1]), pc.to_bitmap(pb[2], pb[3])
        return [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
    witness(p, img.shape[1], img.shape[0], [(l, px(l["pb"])) for l in pg["lines"]])
    return {"id": p, "w": img.shape[1], "h": img.shape[0], "imgs": [px(x["pb"]) for x in pg["images"]]}


def _figures(pg, p):
    """Raster images of a page written from its layer -> [(height on the page, figure line)]."""
    out = []
    for k, x in enumerate(pg["images"], 1):
        name = f"{p}-img{k}.png"
        try:
            x["obj"].get_bitmap(render=True).to_pil().convert("RGB").save(C.FIGS / name)
        except Exception as e:
            print(f"  WARN: {p}: image {k} could not be extracted ({type(e).__name__}); it is left out", flush=True)
            continue
        out.append((x["b"][1], f"[[FIG file={name} | n=- | cap=]]"))
    return out


def ingest(path, cf, force=False, spec=""):
    pdf = str(path)
    doc = open_pdf(pdf)
    n = len(doc)
    idxs = C.page_range(spec, n) if spec else list(range(n))
    same_pages([i + 1 for i in idxs], force, spec)
    renumber([{"id": C.pid(k), "src": i + 1} for k, i in enumerate(idxs, 1)])
    how = tri(cf.get("transcribe"))
    pages, size = survey(doc, idxs, C.SRC_LANG)
    plist, rows, write, render, drawn, prev_open = [], [], [], [], [], False
    for k, (i, pg) in enumerate(zip(idxs, pages), 1):
        p = C.pid(k)
        via, why = decide(pg, how)
        md = C.TRX / f"{p}.md"
        if via == "layer" and (force or not C.is_ok(md)):
            figs = _figures(pg, p) if pg["images"] else []
            bs, starts, ends = blocks(pg, size, C.SRC_LANG, figs)
            md.write_text(page_text(p, bs, pg["printed"], starts == "yes" or (starts == "maybe" and prev_open), ends),
                          encoding="utf-8")
            s = S.scale(cf, pg["w"], pg["h"])
            witness(p, pg["w"] * s, pg["h"] * s, [(l, [l["x0"] * s, l["y0"] * s, l["x1"] * s, l["y1"] * s]) for l in pg["lines"]])
            write.append(p)
            if pg["marks"] or pg["rules"]:
                drawn.append(p)
        elif via == "transcribe" and (force or not (C.CLEAN / f"{p}.jpg").exists()):
            render.append((pdf, i, p, cf))
        body = pg["body"]
        prev_open = open_end(body, size)
        plist.append({"id": p, "src": i + 1, "paged": True, "via": via})
        clean = "-" if pg["clean"] is None else pg["clean"]
        rows.append(f"{p}\t{i + 1}\t{via}\t{pg['words']}\t{clean}\t{pg['cols']}\t{len(pg['images'])}\t{why}")
    C.jsave(C.STATE / "pages.json", plist)
    (C.WORK / "pages.tsv").write_text("page\tsrc\thow\twords\tclean\tcols\timages\treason\n" + "\n".join(rows) + "\n", encoding="utf-8")
    bad = accept(write)
    tids = [x["id"] for x in plist if x["via"] == "transcribe"]
    extra = {}
    if render:
        for r in S.pool(_render, render, S.workers(cf), "render+witness"):
            extra[r["id"]] = [(b, 1.0) for b in r["imgs"]]
            (C.CAND / f"{r['id']}.json").unlink(missing_ok=True)
    if tids:
        stats, todo = S.analyze(tids, cf, None, force, extra, "candidates")
        S.views(tids, cf, todo, force)
    nl = len(plist) - len(tids)
    print(f"INIT OK: text PDF, {len(idxs)} pages: {nl} written from the text layer and done, "
          f"{len(tids)} left to transcribe (layer as witness); words ~{sum(pg['words'] for pg in pages)}; "
          f"transcribe={how} -> work/pages.tsv")
    if len(idxs) != n:
        print(f"  note: subset run, PDF pages {idxs[0] + 1}-{idxs[-1] + 1} of {n}; page ids restart at p0001 (work/pages.tsv maps them)")
    if drawn:
        print(f"  WARN: {len(drawn)} pages written from the layer have drawn shapes or rules (drawings, boxes, "
              f"tables) that only a worker carries (transcribe=auto): {' '.join(drawn[:12])}")
    if bad:
        sys.exit(f"ERROR: {len(bad)} pages written from the layer fail check-page: {' '.join(bad)}")
    print("  next: ./mb status")
