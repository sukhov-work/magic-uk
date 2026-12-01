"""check-page: validate a page transcription, compare it with the witness (OCR or text layer),
crop its figures, and build a contact sheet the transcriber looks at once."""
import collections, pathlib, re, sys
import cv2
import numpy as np
from . import common as C, figdetect

HEADER = re.compile(r"^<!-- page (p\d{4,}) \| printed (\S+) \| starts_mid (yes|no) \| ends_mid (yes|no) -->\s*$")
CAPLIKE = re.compile(r"^\s*(fig|figure|figs|plate|illus|illustration)\b", re.I)
WORD = re.compile(r"[^\W\d_]+")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
META_LINE = re.compile(r"^(\s|#|- |[\w.\"'-]+\s*[:=]|\[[\w.\"' -]+\]$|$)")
GRID = re.compile(r"^\+[-=:+]+\+")
LIST = re.compile(r"^([-*+] |\d+[.)] )")
NOTE = re.compile(r"^\[\^[^\]]+\]:")


def words(t):
    return [w for w in WORD.findall(t.lower()) if len(w) >= 2]


def _front(lines):
    """Length of a YAML (---) or TOML (+++) front-matter block at the top, 0 if there is none."""
    if not lines or lines[0].strip() not in ("---", "+++"):
        return 0
    close = ("---", "...") if lines[0].strip() == "---" else ("+++",)
    end = next((k for k in range(1, len(lines)) if lines[k].strip() in close), 0)
    if end < 2 or not all(META_LINE.match(x) for x in lines[1:end]):
        return 0
    return end + 1


def fence(code, lang=""):
    """Code as a fenced block, the fence longer than any backtick run inside it."""
    tick = "`" * max(3, max((len(r) for r in re.findall(r"`+", code)), default=0) + 1)
    return f"{tick}{lang}\n{code}\n{tick}"


def _fenced(b):
    return fence("\n".join(x[4:] if x.startswith("    ") else x[1:] if x.startswith("\t") else x for x in b.rstrip().split("\n")))


def split_blocks(text, code=False):
    """Blocks separated by blank lines. Front matter, a fenced code block, and the indented
    continuation of a list item or footnote each stay one block, blank lines included.
    code: an indented code block becomes a fenced one (same rendering) instead of losing its indent."""
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    k = _front(lines)
    raw = ["\n".join(lines[:k])] if k else []
    cur, fence = [], ""
    for line in lines[k:]:
        if fence:
            cur.append(line)
            s = line.strip()
            if s[:1] == fence[0] and set(s) == {fence[0]} and len(s) >= len(fence):
                fence = ""
            continue
        m = FENCE.match(line)
        if m:
            fence = m.group(1)
        if line.strip() or fence:
            cur.append(line)
        elif cur:
            raw.append("\n".join(cur))
            cur = []
    if cur:
        raw.append("\n".join(cur))
    out, held = [], ""
    for b in raw:
        if out and b[:1] in (" ", "\t") and (LIST.match(out[-1]) or NOTE.match(out[-1])):
            out[-1] += "\n\n" + b.rstrip()
        elif code and b.strip() and all(x.startswith(("    ", "\t")) or not x.strip() for x in b.split("\n")):
            if held:
                out.pop()
            held = (held + "\n\n" if held else "") + b
            out.append(_fenced(held))
            continue
        elif b.strip():
            out.append(b.strip())
        held = ""
    return out


def parse_page(path):
    """-> (header dict | None, [blocks])"""
    text = pathlib.Path(path).read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    hdr = None
    if lines:
        m = HEADER.match(lines[0])
        if m:
            hdr = {"page": m.group(1), "printed": m.group(2), "starts_mid": m.group(3) == "yes", "ends_mid": m.group(4) == "yes"}
            lines = lines[1:]
    return hdr, split_blocks("\n".join(lines))


SKIP = re.compile(r"^\[\[SKIP\b[^\]]*\]\]$")


def btype(b):
    if SKIP.match(b):
        return "skip"
    if C.FIG.match(b):
        return "fig"
    if b.startswith("[[FIG"):
        return "badfig"
    if _front(b.split("\n")) == b.count("\n") + 1:
        return "front"
    if FENCE.match(b):
        return "code"
    m = re.match(r"^(#{1,4}) \S", b)
    if m:
        return "h" + str(len(m.group(1)))
    if b.startswith(">"):
        return "quote"
    if b.startswith("|") or GRID.match(b):
        return "table"
    if NOTE.match(b):
        return "note"
    if LIST.match(b):
        return "list"
    return "p"


def plain(b):
    d = C.parse_fig(b)
    if d:
        return d.get("cap", "") + " " + d.get("labels", "")
    return re.sub(r"[#>*_|`\[\]^]", " ", b)


def ref_box(ref, cands, W, H):
    """'c1+c3' or 'box=x0,y0,x1,y1' (page percent) -> (px box, manual?) or raises ValueError."""
    if ref.startswith("box="):
        v = [float(x) for x in ref[4:].split(",")]
        if len(v) != 4 or not (0 <= v[0] < v[2] <= 100 and 0 <= v[1] < v[3] <= 100):
            raise ValueError(f"bad box '{ref}': need box=x0,y0,x1,y1 in page percent with x0<x1, y0<y1")
        if v[2] - v[0] < 3 or v[3] - v[1] < 2:
            raise ValueError(f"box '{ref}' is too small to be a figure")
        return [int(v[0] / 100 * W), int(v[1] / 100 * H), int(v[2] / 100 * W), int(v[3] / 100 * H)], True
    ids = [x.strip() for x in ref.split("+")]
    by = {c["id"]: c["b"] for c in cands}
    for i in ids:
        if i not in by:
            raise ValueError(f"unknown candidate '{i}' (page has: {' '.join(by) or 'none'}); use box=x0,y0,x1,y1")
    bs = [by[i] for i in ids]
    return [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)], False


def crop_figure(img, box, manual, lines, masks=()):
    """Crop a figure, remove intruding body text and captions, whiten the paper."""
    H, W = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    x0, y0, x1, y1 = box
    if manual:  # tighten a hand-given box to the ink inside it
        ink = figdetect._ink(gray)
        for l in lines:
            if figdetect.nwords(l) >= 3:
                b = l["b"]
                ink[max(0, b[1]):b[3], max(0, b[0]):b[2]] = 0
        sub = ink[y0:y1, x0:x1]
        ys, xs = np.where(sub > 0)
        if len(xs) > 50:
            tb = [x0 + int(xs.min()), y0 + int(ys.min()), x0 + int(xs.max()), y0 + int(ys.max())]
            if (tb[2] - tb[0]) * (tb[3] - tb[1]) >= 0.2 * (x1 - x0) * (y1 - y0):
                x0, y0, x1, y1 = tb
    core = (x0, y0, x1, y1)
    pad = int(0.012 * W)
    cx0, cy0, cx1, cy1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    crop = img[cy0:cy1, cx0:cx1].copy()
    paper = int(np.percentile(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), 92))
    for l in lines:
        b = l["b"]
        mx, my = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        outside = not (core[0] <= mx <= core[2] and core[1] <= my <= core[3])
        if outside and (figdetect.nwords(l) >= 3 or CAPLIKE.match(l["t"])):
            ax0, ay0, ax1, ay1 = max(b[0] - 3, cx0), max(b[1] - 3, cy0), min(b[2] + 3, cx1), min(b[3] + 3, cy1)
            if ax1 > ax0 and ay1 > ay0:
                crop[ay0 - cy0:ay1 - cy0, ax0 - cx0:ax1 - cx0] = paper
    for mb in masks:  # hand-given rectangles of body text that sit inside the figure's box
        ax0, ay0, ax1, ay1 = max(mb[0], cx0), max(mb[1], cy0), min(mb[2], cx1), min(mb[3], cy1)
        if ax1 > ax0 and ay1 > ay0:
            crop[ay0 - cy0:ay1 - cy0, ax0 - cx0:ax1 - cx0] = paper
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    if float(hsv[..., 1].mean()) < 28:
        crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    g = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    lo, hi = float(np.percentile(g, 1)), float(np.percentile(g, 92))
    if hi - lo > 40:  # paper to white, ink to black; linear, so photos survive
        crop = np.clip((crop.astype(np.float32) - lo) * 255.0 / (hi - lo), 0, 255).astype(np.uint8)
    m = max(crop.shape[:2])
    if m > 1600:
        crop = cv2.resize(crop, None, fx=1600 / m, fy=1600 / m, interpolation=cv2.INTER_AREA)
    return crop, core


def contact_sheet(items, out_path):
    """items: [(label, image)] -> one grid image."""
    from PIL import Image, ImageDraw
    from .ingest import _font
    cell, lab, cols = 430, 30, min(4, max(1, len(items)))
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * (cell + lab)), "white")
    d = ImageDraw.Draw(sheet)
    f = _font(18)
    for i, (label, im) in enumerate(items):
        rgb = cv2.cvtColor(im, cv2.COLOR_GRAY2RGB if im.ndim == 2 else cv2.COLOR_BGR2RGB)
        pim = Image.fromarray(rgb)
        pim.thumbnail((cell - 12, cell - 12))
        cx, cy = (i % cols) * cell, (i // cols) * (cell + lab)
        sheet.paste(pim, (cx + 6, cy + lab + 6))
        d.rectangle([cx + 1, cy + 1, cx + cell - 2, cy + cell + lab - 2], outline=(160, 160, 160))
        d.text((cx + 8, cy + 5), label, fill="black", font=f)
    sheet.save(out_path, quality=85)


def check_page(p):
    """-> (errors, warns, infos, metrics, crops[(label, img, filename)])"""
    E, Wn, I = [], [], []
    md = C.TRX / f"{p}.md"
    if not md.exists():
        return [f"{p}: missing file {C.rel(md)}"], Wn, I, {}, []
    hdr, blocks = parse_page(md)
    if hdr is None:
        E.append(f"{p}: first line must be: <!-- page {p} | printed N | starts_mid yes|no | ends_mid yes|no -->")
        return E, Wn, I, {}, []
    if hdr["page"] != p:
        E.append(f"{p}: header says {hdr['page']}")
    seen = (C.OCR / f"{p}.json").exists()
    ocrd = C.jload(C.OCR / f"{p}.json", {"lines": []})
    cands = C.jload(C.CAND / f"{p}.json", [])
    clean = C.CLEAN / f"{p}.jpg"
    img = cv2.imread(str(clean)) if clean.exists() else None
    H, W = img.shape[:2] if img is not None else (ocrd.get("h", 0), ocrd.get("w", 0))
    crops, cores, used, nfile, flags = [], [], set(), 0, []
    for b in blocks:
        t = btype(b)
        if t == "badfig":
            E.append(f"{p}: malformed figure token (must be one line): {b[:70]}")
        if re.search(r"^y\d\d x\d\d", b, re.M):
            E.append(f"{p}: witness markers (yNN xNN |) left in the transcription")
        d = C.parse_fig(b) if t == "fig" else None
        if d and "file" in d:
            name = d["file"]
            if not name or "/" in name or "\\" in name or name.startswith(".") or not (C.FIGS / name).is_file():
                E.append(f"{p}: figure file '{name}' is not in {C.rel(C.FIGS)}")
            nfile += 1
            if d.get("flag"):
                flags.append(f"{name}: {d['flag']}")
        elif d:
            if img is None:
                E.append(f"{p}: no page image {C.rel(clean)} to crop figure '{d['ref']}' from; "
                         "a page from a born-digital source names its image with file=")
                continue
            try:
                box, manual = ref_box(d["ref"], cands, W, H)
            except ValueError as e:
                E.append(f"{p}: {e}")
                continue
            used.update(x.strip() for x in d["ref"].split("+"))
            masks = []
            try:  # optional ' | mask=x0,y0,x1,y1' in page percent; several rectangles separated by ';'
                for part in filter(None, (x.strip() for x in d.get("mask", "").split(";"))):
                    v = [float(x) for x in part.split(",")]
                    if len(v) != 4 or not (0 <= v[0] < v[2] <= 100 and 0 <= v[1] < v[3] <= 100):
                        raise ValueError(part)
                    masks.append((int(v[0] * W / 100), int(v[1] * H / 100), int(v[2] * W / 100), int(v[3] * H / 100)))
            except ValueError as e:
                E.append(f"{p}: bad mask '{e}': need mask=x0,y0,x1,y1 in page percent")
                continue
            im, core = crop_figure(img, box, manual, ocrd["lines"], masks)
            k = len(crops) + 1
            crops.append((f"{p} f{k} = {d['ref'][:22]}", im, f"{p}_f{k}.jpg"))
            cores.append(core)
            if d.get("flag"):  # optional ' | flag=<short reason>': the crop stays, the report lists the reason
                flags.append(f"{p}_f{k}.jpg: {d['flag']}")
    skipped = any(btype(b) == "skip" for b in blocks)
    text = " ".join(plain(b) for b in blocks if btype(b) != "skip")
    A = collections.Counter(words(text))
    olines = ocrd["lines"]
    V = collections.Counter(w for l in olines for w in words(l["t"]))
    nv, na = sum(V.values()), sum(A.values())
    conf = float(np.mean([l["c"] for l in olines])) if olines else 0.0
    m = {"words": na, "ocr_words": nv, "nfig": len(crops) + nfile, "recall": None, "precision": None, "suspect": False,
         "flags": flags}
    if skipped:
        I.append(f"{p}: marked SKIP; not compared with the witness")
    elif not seen:
        I.append(f"{p}: no witness for this page; not compared")
    elif nv >= 40 and conf >= 0.5:
        inter = sum((A & V).values())
        m["recall"], m["precision"] = round(inter / nv, 3), round(inter / max(1, na), 3)
        aset = set(A)
        missing = []
        for l in sorted(olines, key=lambda l: (l["b"][1], l["b"][0])):
            lw = words(l["t"])
            cx, cy = (l["b"][0] + l["b"][2]) / 2, (l["b"][1] + l["b"][3]) / 2
            if len(lw) < 4 or any(c[0] <= cx <= c[2] and c[1] <= cy <= c[3] for c in cores):
                continue
            if sum(w in aset for w in lw) / len(lw) < 0.5:
                missing.append(f"y{round(100 * l['b'][1] / H):02d} x{round(100 * l['b'][0] / W):02d} | {l['t']}")
        if missing:
            Wn.append(f"{p}: {len(missing)} witness lines are not in your transcription. Look at the image there; "
                      "add them if they are body text, ignore if header/footer/label:\n    " + "\n    ".join(missing[:14]))
        vset = set(V)
        unsup = []
        for s in re.split(r"(?<=[.!?])\s+", " ".join(plain(b) for b in blocks if btype(b) != "fig")):
            sw = words(s)
            if len(sw) >= 6 and sum(w in vset for w in sw) / len(sw) < 0.5:
                unsup.append(s.strip()[:110])
        if unsup:
            Wn.append(f"{p}: {len(unsup)} sentences have little support in the witness. Re-read them against the image:\n    "
                      + "\n    ".join(unsup[:8]))
        m["suspect"] = m["recall"] < 0.7 or m["precision"] < 0.7
    elif nv >= 40 and na < 10:
        E.append(f"{p}: transcription is empty but the witness has about {nv} words")
    area = W * H
    for c in cands if area else []:
        b = c["b"]
        if c["id"] not in used and (b[2] - b[0]) * (b[3] - b[1]) >= 0.03 * area:
            I.append(f"{p}: candidate {c['id']} ({round(100 * (b[2] - b[0]) * (b[3] - b[1]) / area)}% of page) is not used; "
                     "fine if it is not a figure")
    return E, Wn, I, m, crops


def main(argv):
    ids = [a for a in argv if re.fullmatch(r"p\d{4,}", a)]
    if not ids:
        sys.exit("usage: ./mb check-page p0001 [p0002 ...]")
    C.ensure_dirs()
    bad, sheet = 0, []
    for p in ids:
        E, Wn, I, m, crops = check_page(p)
        for old in C.FIGS.glob(f"{p}_f*.jpg"):
            old.unlink()
        for x in E:
            print("ERROR", x)
        for x in Wn:
            print("WARN ", x)
        for x in I:
            print("info ", x)
        if E:
            bad += 1
            continue
        for label, im, fn in crops:
            cv2.imwrite(str(C.FIGS / fn), im, [cv2.IMWRITE_JPEG_QUALITY, 90])
            sheet.append((label, im))
        C.mark_ok(C.TRX / f"{p}.md", **m)
        (C.CLAIMS / p).unlink(missing_ok=True)
        r = "" if m["recall"] is None else f" recall={m['recall']} precision={m['precision']}"
        print(f"ok    {p}: words={m['words']} figs={m['nfig']}{r}{' SUSPECT' if m['suspect'] else ''}"
              + (f" flagged={len(m['flags'])}" if m["flags"] else ""))
    for i in range(0, len(sheet), 12):
        out = C.CONTACT / f"{ids[0]}_{i // 12 + 1}.jpg"
        contact_sheet(sheet[i:i + 12], str(out))
        print(f"LOOK  Read {C.rel(out)} and confirm every crop shows the whole figure and no body text")
    sys.exit(1 if bad else 0)
