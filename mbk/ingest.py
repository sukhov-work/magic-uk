"""init: read the source through its adapter (mbk/adapters). The image stages of a paginated
source live here: render, deskew, split spreads, OCR witness, figure candidates, annotated views.
Idempotent: finished pages are skipped. Nothing here binarizes an image that is kept."""
import multiprocessing as mp, os, time
import cv2
import numpy as np
from . import common as C, figdetect, ocr

MAGENTA = (255, 0, 200)


def _skew(gray):
    """Projection-profile deskew estimate in degrees (positive = rotate counter-clockwise to fix)."""
    s = 700 / max(gray.shape)
    g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ink = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    h, w = ink.shape
    def score(a):
        M = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
        r = cv2.warpAffine(ink, M, (w, h), flags=cv2.INTER_NEAREST)
        p = r.sum(axis=1).astype(np.float64)
        return float(((p[1:] - p[:-1]) ** 2).sum())
    base = score(0.0)
    best, bs = 0.0, base
    for a in np.arange(-5, 5.01, 0.5):
        sc = score(float(a))
        if sc > bs:
            best, bs = float(a), sc
    for a in np.arange(best - 0.4, best + 0.41, 0.1):
        sc = score(float(a))
        if sc > bs:
            best, bs = float(a), sc
    if abs(best) < 0.2 or bs < base * 1.05:
        return 0.0
    return round(best, 2)


def _rotate(img, ang):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1.0)
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _gutter(gray):
    s = 600 / max(gray.shape)
    g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    col = figdetect._ink(g).sum(axis=0).astype(np.float64)
    col = np.convolve(col, np.ones(9) / 9, mode="same")
    w = len(col)
    a, b = int(w * 0.40), int(w * 0.60)
    band = col[a:b]
    quiet = np.where(band <= band.min() + 0.02 * (band.max() - band.min() + 1))[0]
    mid = (b - a) / 2  # among equally empty columns take the one nearest the centre
    return int((a + int(quiet[np.argmin(np.abs(quiet - mid))])) / s)


def scale(cf, wpt, hpt):
    """Render scale of a page of wpt x hpt points: the profile's dpi, capped at max_side_px."""
    return min(cf["dpi"] / 72, cf["max_side_px"] / max(wpt, hpt))


def raster(page, s):
    """A PDF page rendered at scale s -> (pdfium bitmap, BGR image)."""
    bm = page.render(scale=s)
    return bm, cv2.cvtColor(np.array(bm.to_pil().convert("RGB")), cv2.COLOR_RGB2BGR)


def _render(job):
    pdf, idx, cf = job
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    page = doc[idx]
    img = raster(page, scale(cf, *page.get_size()))[1]
    rot = int(cf.get("rotate") or 0) % 360
    if rot:
        img = np.ascontiguousarray(np.rot90(img, k=(360 - rot) // 90))
    parts = [img]
    h, w = img.shape[:2]
    if cf["split_spreads"] != "off" and (cf["split_spreads"] == "on" or w / h >= 1.25):
        gx = _gutter(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        parts = [img[:, :gx], img[:, gx:]]
    out = []
    for k, part in enumerate(parts):
        ang = _skew(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY))
        if ang:
            part = _rotate(part, ang)
        name = f"_tmp_{idx:05d}_{k}.jpg"
        cv2.imwrite(str(C.CLEAN / name), part, [cv2.IMWRITE_JPEG_QUALITY, 92])
        out.append({"tmp": name, "src": idx + 1, "part": k, "w": part.shape[1], "h": part.shape[0], "skew": ang})
    return out


def _analyze(job):
    """OCR witness (when langs is not None) + CV candidates for one page."""
    p, langs = job
    img = cv2.imread(str(C.CLEAN / f"{p}.jpg"))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    oj = C.OCR / f"{p}.json"
    err = ""
    if langs is not None and not oj.exists():
        try:
            ocr.run(str(C.CLEAN / f"{p}.jpg"), oj, langs)
        except Exception as e:  # keep going: the pipeline works without OCR
            err = f"{type(e).__name__}: {e}"
    data = C.jload(oj, {"w": img.shape[1], "h": img.shape[0], "lines": []})
    (C.OCR / f"{p}.txt").write_text(ocr.draft_text(data) if data["lines"] else "(no witness text for this page)\n", encoding="utf-8")
    boxes = figdetect.cv_candidates(gray, data["lines"])
    words = sum(len(l["t"].split()) for l in data["lines"])
    conf = float(np.mean([l["c"] for l in data["lines"]])) if data["lines"] else 0.0
    return {"id": p, "cv": boxes, "ocr_lines": len(data["lines"]), "ocr_words": words, "ocr_conf": round(conf, 3), "ocr_err": err}


def _font(size):
    from PIL import ImageFont
    for f in (C.FONTS / "DejaVuSans-Bold.ttf", C.FONTS / "DejaVuSans.ttf"):
        if f.exists():
            return ImageFont.truetype(str(f), size)
    return ImageFont.load_default()


def make_view(img, cands, out_path, view_px, y0f=0.0, y1f=1.0):
    """Page (or a horizontal band of it) with percent rulers and numbered candidate boxes."""
    from PIL import Image, ImageDraw
    H, W = img.shape[:2]
    ya, yb = int(H * y0f), int(H * y1f)
    crop = img[ya:yb]
    M = 46
    s = min((view_px - M) / crop.shape[1], (view_px - M) / crop.shape[0], 1.0)
    small = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    canvas = Image.new("RGB", (sw + M, sh + M), "white")
    canvas.paste(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)), (M, M))
    d = ImageDraw.Draw(canvas)
    f = _font(17)
    for pct in range(0, 101, 5):
        x = M + pct / 100 * W * s
        d.line([(x, M - (14 if pct % 10 == 0 else 7)), (x, M)], fill="black", width=2)
        if pct % 10 == 0:
            d.text((x + 3, 2), str(pct), fill="black", font=f)
        yfull = pct / 100 * H
        if ya <= yfull <= yb:
            y = M + (yfull - ya) * s
            d.line([(M - (14 if pct % 10 == 0 else 7), y), (M, y)], fill="black", width=2)
            if pct % 10 == 0:
                d.text((2, y + 2), str(pct), fill="black", font=f)
    ft = _font(22)
    for c in cands:
        x0, y0, x1, y1 = c["b"]
        if y1 <= ya or y0 >= yb:
            continue
        r = [M + x0 * s, M + (max(y0, ya) - ya) * s, M + x1 * s, M + (min(y1, yb) - ya) * s]
        d.rectangle(r, outline=MAGENTA, width=3)
        tw = d.textlength(c["id"], font=ft) + 10
        ty = max(M, r[1] - 28)
        d.rectangle([r[0], ty, r[0] + tw, ty + 28], fill=MAGENTA)
        d.text((r[0] + 5, ty + 2), c["id"], fill="white", font=ft)
    canvas.save(out_path, quality=88)


def _views(job):
    p, view_px = job
    img = cv2.imread(str(C.CLEAN / f"{p}.jpg"))
    cands = C.jload(C.CAND / f"{p}.json", [])
    make_view(img, cands, str(C.VIEW / f"{p}.jpg"), view_px)
    make_view(img, cands, str(C.VIEW / f"{p}_a.jpg"), view_px, 0.0, 0.56)
    make_view(img, cands, str(C.VIEW / f"{p}_b.jpg"), view_px, 0.44, 1.0)
    return p


def pool(fn, jobs, workers, label):
    t = time.time()
    if workers <= 1 or len(jobs) <= 1:
        res = [fn(j) for j in jobs]
    else:
        with mp.get_context("spawn").Pool(workers) as p:
            res = p.map(fn, jobs, chunksize=1)
    print(f"  {label}: {len(jobs)} items in {time.time() - t:.0f}s", flush=True)
    return res


def workers(cf):
    return max(1, min(int(cf.get("workers", 4)), os.cpu_count() or 2))


def analyze(ids, cf, langs, force=False, extra=None, label="ocr+candidates"):
    """Witness and figure candidates for the pages that have none yet -> (stats by page, pages redone).
    extra: page id -> [(box, score)] boxes the source itself knows, such as the images of a text PDF."""
    todo = [p for p in ids if force or not (C.CAND / f"{p}.json").exists()]
    stats = {s["id"]: s for s in C.jload(C.WORK / "pages_stats.json", [])}
    if todo:
        res = pool(_analyze, [(p, langs) for p in todo], min(workers(cf), int(cf.get("ocr_workers", 3))), label)
        use_yolo = cf["detector"] in ("auto", "yolo") and figdetect.yolo_available()
        if cf["detector"] == "yolo" and not use_yolo:
            print("  WARN: detector=yolo but doclayout-yolo is not installed; using CV", flush=True)
        t = time.time()
        for r in res:
            y = []
            if use_yolo:
                try:
                    y = figdetect.yolo_candidates(C.CLEAN / f"{r['id']}.jpg")
                except Exception as e:
                    print(f"  WARN: YOLO failed ({type(e).__name__}: {e}); falling back to CV for the rest", flush=True)
                    use_yolo = False
            cands = figdetect.combine(y, r.pop("cv"), (extra or {}).get(r["id"], ()))
            C.jsave(C.CAND / f"{r['id']}.json", cands)
            r["cands"] = len(cands)
            r["detector"] = "yolo+cv" if use_yolo else "cv"
            stats[r["id"]] = r
        if use_yolo:
            print(f"  yolo: {len(res)} pages in {time.time() - t:.0f}s", flush=True)
        C.jsave(C.WORK / "pages_stats.json", [stats[p] for p in ids if p in stats])
    return stats, todo


def views(ids, cf, todo, force=False):
    vt = [p for p in ids if force or p in todo or not (C.VIEW / f"{p}_b.jpg").exists()]
    if vt:
        pool(_views, [(p, int(cf["view_px"])) for p in vt], workers(cf), "views")


def main(argv):
    """./mb init [PATH] [--force] [--pages=A-B]: PATH overrides the profile's source."""
    from . import adapters
    force = "--force" in argv
    args = [a for a in argv if not a.startswith("--")]
    spec = next((a.split("=", 1)[1] for a in argv if a.startswith("--pages=")), "")
    cf = C.cfg()
    path = adapters.source(args[0] if args else "")
    kind = adapters.kind(path, cf["source_type"])
    C.ensure_dirs()
    C.clock()
    if spec and kind not in ("scan-pdf", "text-pdf"):
        print(f"  note: --pages applies to PDF sources; {kind} is read whole", flush=True)
    adapters.module(kind).ingest(path, cf, force=force, spec=spec)
