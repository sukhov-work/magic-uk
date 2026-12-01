"""Apple Vision OCR through ocrmac. Used as a cheap second opinion: a character-accuracy
draft for the transcriber, an omission/hallucination check, and text boxes for figure cropping.
Not the source of truth for reading order."""
import json, pathlib


def available():
    try:
        from ocrmac import ocrmac  # noqa: F401
        return True
    except Exception:
        return False


def supported():
    """Language tags Vision reads at the accurate level (en-US, de-DE, zh-Hant, vi-VT ...); [] when unknown."""
    try:
        import Vision
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(0)
        return [str(x) for x in req.supportedRecognitionLanguagesAndReturnError_(None)[0]]
    except Exception:
        return []


def tags(codes, have):
    """Profile codes (en, pt-br, zh-tw) or Vision tags -> (Vision tags, codes Vision does not read)."""
    out, miss = [], []
    for c in codes:
        c = str(c).strip().replace("_", "-")
        lc = c.lower()
        main = lc.split("-")[0]
        same = [t for t in have if t.lower().split("-")[0] == main]
        if main == "zh" and any(x in lc for x in ("hant", "tw", "hk", "mo")):
            same = [t for t in same if "hant" in t.lower()] or same
        hit = next((t for t in have if t.lower() == lc), None) or (same[0] if same else None)
        if hit and hit not in out:
            out.append(hit)
        elif not hit:
            miss.append(c)
    return out, miss


def engine(cf, src_lang):
    """-> (Vision language tags, or None when no OCR runs; a message for the run log or '').
    [] means OCR runs and Vision picks the language itself."""
    want = str(cf.get("ocr_engine") or "auto").strip().lower()
    if want in ("none", "off", "false", "no"):
        return None, "ocr_engine=none; continuing without the OCR second opinion"
    if not available():
        return None, "ocrmac not importable; continuing without the OCR second opinion"
    codes = cf.get("ocr_languages") or [src_lang]
    if isinstance(codes, str):
        codes = [x for x in codes.replace(",", " ").split() if x]
    have = supported()
    if not have:
        return [], ""
    langs, miss = tags(codes, have)
    if not langs:
        return None, (f"Apple Vision does not read {', '.join(miss)}; continuing without the OCR second opinion "
                      f"(ocr_languages may name any of: {' '.join(have)})")
    return langs, (f"Apple Vision does not read {', '.join(miss)}; OCR runs with {' '.join(langs)}" if miss else "")


def run(image_path, out_json, langs=None):
    """Write {"w","h","lines":[{"t","c","b":[x0,y0,x1,y1]}]} in pixel coords. Returns line count."""
    from PIL import Image
    from ocrmac import ocrmac
    im = Image.open(image_path)
    W, H = im.size
    res = ocrmac.OCR(im, recognition_level="accurate", language_preference=list(langs) if langs else None).recognize()
    lines = []
    for text, conf, bbox in res:
        x, y, w, h = bbox  # Vision: normalized, origin bottom-left
        x0, x1 = x * W, (x + w) * W
        y1 = (1 - y) * H
        y0 = y1 - h * H
        lines.append({"t": text, "c": round(float(conf), 3), "b": [round(x0), round(y0), round(x1), round(y1)]})
    pathlib.Path(out_json).write_text(json.dumps({"w": W, "h": H, "lines": lines}, ensure_ascii=False), encoding="utf-8")
    return len(lines)


def draft_text(ocr):
    """Human-readable draft: one OCR line per row with its position in page percent."""
    W, H = ocr["w"], ocr["h"]
    rows = sorted(ocr["lines"], key=lambda l: (round(l["b"][1] / H * 50), l["b"][0]))
    out = []
    for l in rows:
        y = round(100 * l["b"][1] / H)
        x = round(100 * l["b"][0] / W)
        q = " ?" if l["c"] < 0.5 else ""
        out.append(f"y{y:02d} x{x:02d}{q} | {l['t']}")
    return "\n".join(out) + "\n"
