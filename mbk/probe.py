"""probe: look at a source before a run and suggest how to handle it. Deterministic, no model, a
few seconds: at most eight pages are sampled. Prints PROBE lines, writes state/probe.json when a
work is selected, and makes one contact sheet of the sampled pages for the orchestrator to look at.
Time estimates use the rates of the first full run (DESIGN.md), measured with 8 workers."""
import math, pathlib, re, sys, tempfile
from . import common as C
from .pagecheck import WORD

PAGES_MIN, WORDS_MIN, MEASURED_WITH = 3.7, 1070, 8
EDIT, REVIEW, FIXED = 20 / 32, 10 / 32, 22
SCRIPTS = (("[Ѐ-ӿ]", ("uk", "ru", "bg", "mk")), ("[Ͱ-Ͽ]", ("el",)),
           ("[؀-ۿ]", ("ar", "fa", "ur")), ("[֐-׿]", ("he",)), ("[ऀ-ॿ]", ("hi",)),
           ("[ঀ-৿]", ("bn",)), ("[஀-௿]", ("ta",)), ("[가-힯]", ("ko",)),
           ("[぀-ヿ]", ("ja",)), ("[一-鿿]", ("zh",)))
LATIN = ("en", "de", "fr", "es", "it", "pt", "nl", "sv", "da", "nb", "fi", "pl", "cs", "sk", "sl", "hu", "ro",
         "tr", "id", "ms", "ca", "lt", "lv", "vi", "fil", "is", "sh")


def guess_lang(text):
    """-> (language code, share of words among its 300 most frequent) or ('', 0.0) when unsure.
    The script picks the candidates; wordfreq's frequent-word lists pick among them."""
    text = text[:200000]
    letters = sum(ch.isalpha() for ch in text)
    if letters < 40:
        return "", 0.0
    count = {s: len(re.findall(s[0], text)) for s in SCRIPTS}
    best = max(count, key=count.get)
    share = count[best] / letters
    cands = best[1] if share >= 0.5 else LATIN
    if len(cands) == 1:
        return cands[0], round(share, 2)
    toks = [w for w in WORD.findall(text.lower()) if not w.isdigit()][:5000]
    try:
        import wordfreq
    except Exception:
        return "", 0.0
    score = {}
    for lang in cands:
        try:
            top = set(wordfreq.top_n_list(lang, 300, wordlist="small"))
        except Exception:
            continue
        score[lang] = sum(w in top for w in toks) / max(1, len(toks))
    if not score:
        return "", 0.0
    lang = max(score, key=score.get)
    return (lang, round(score[lang], 2)) if score[lang] >= 0.15 else ("", round(score[lang], 2))


def _sheet(items, name, have):
    """One contact sheet of [(label, BGR image)] in work/contact/ -> its path; none without a work."""
    from .pagecheck import contact_sheet
    if not items or not have:
        return None
    out = C.CONTACT / f"probe_{name}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    contact_sheet(items, str(out))
    return out


def _render(page):
    from .ingest import raster, scale
    return raster(page, scale({"dpi": 150, "max_side_px": 1800}, *page.get_size()))[1]


def _ocr(job):
    """OCR one sampled scan image -> its lines; [] when the engine fails."""
    img, out, langs = job
    from . import ocr
    try:
        ocr.run(img, out, langs)
        return C.jload(out, {}).get("lines", [])
    except Exception:
        return []


def pdf(path, kind, cf, R, have):
    import cv2, numpy as np, pypdfium2 as pdfium
    from .adapters import text_pdf as T
    try:
        doc = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as e:
        R["warnings"].append(f"cannot open the PDF ({e}): unlock a password-protected file, re-save a damaged one")
        return ""
    n = len(doc)
    idx = T.sample(n)
    text, layered = [], 0
    for i in range(n):
        try:
            t = doc[i].get_textpage().get_text_range()
        except Exception:
            t = ""
        text.append(t)
        layered += len(t.strip()) >= 40
    R.update(pages=n, sampled=[i + 1 for i in idx])
    lang = C.SRC_LANG if have else (guess_lang(" ".join(text))[0] or "en")
    pages, size = T.survey(doc, idx, lang)
    imgs = [_render(doc[i]) for i in idx]
    spreads = sum(im.shape[1] / im.shape[0] >= 1.25 for im in imgs)
    backed = sum(pg["cover"] >= 0.85 for pg in pages)
    R["layer"] = {"pages_with_text": layered, "image_backed_sampled": backed,
                  "clean": [pg["clean"] for pg in pages if pg["words"] >= 20]}
    labels = []
    if kind == "text-pdf":
        from .merge import tri
        how = tri(cf.get("transcribe"))
        dec = [T.decide(pg, how) for pg in pages]
        need = [w for v, w in dec if v == "transcribe"]
        share = len(need) / max(1, len(pages))
        R["layout"] = {"columns": [pg["cols"] for pg in pages], "images": sum(len(pg["images"]) for pg in pages),
                       "need_worker_sampled": len(need), "reasons": sorted(set(need))}
        R["to_transcribe"] = round(share * n)
        R["words"] = sum(len(t.split()) for t in text)
        R["words_per_page"] = round(R["words"] / max(1, n))
        labels = [f"PDF p{i + 1}: {v}" for i, (v, _) in zip(idx, dec)]
        lang_text = " ".join(text)
    else:
        from . import figdetect, ocr
        langs, msg = ocr.engine(cf, lang)
        lines = [[] for _ in imgs]
        if langs is not None:
            from .ingest import pool
            with tempfile.TemporaryDirectory(prefix="mb_probe_") as tmp:
                jobs = []
                for k, im in enumerate(imgs):
                    f = str(pathlib.Path(tmp) / f"s{k}.jpg")
                    cv2.imwrite(f, im, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    jobs.append((f, f + ".json", langs))
                lines = pool(_ocr, jobs, min(4, len(jobs)), "ocr sample")
        elif msg:
            R["warnings"].append(f"no OCR on the sample: {msg}")
        confs = [l["c"] for ls in lines for l in ls]
        cols = [T.columns([{"x0": l["b"][0], "x1": l["b"][2]} for l in ls]) if len(ls) >= 6 else 0 for ls in lines]
        figs = [len(figdetect.cv_candidates(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), ls)) for im, ls in zip(imgs, lines)]
        words = [sum(len(l["t"].split()) for l in ls) for ls in lines]
        R["scan"] = {"ocr_conf": round(float(np.mean(confs)), 3) if confs else None, "spreads_sampled": spreads,
                     "columns": cols, "figures_per_page": round(sum(figs) / max(1, len(figs)), 2)}
        per = (sum(words) / len(words)) if confs else 0
        R["to_transcribe"] = n + (round(spreads / len(imgs) * n) if cf.get("split_spreads") != "off" else 0)
        R["words"] = round(per * R["to_transcribe"])
        R["words_per_page"] = round(per)
        labels = [f"PDF p{i + 1}: {w} words, {f} fig" for i, w, f in zip(idx, words, figs)]
        lang_text = " ".join(l["t"] for ls in lines for l in ls)
    sheet = _sheet(list(zip(labels, imgs)), pathlib.Path(path).stem, have)
    R["sheet"] = str(sheet) if sheet else ""
    return lang_text


def document(path, kind, R):
    from .adapters import paginate, pandoc
    with tempfile.TemporaryDirectory(prefix="mb_probe_") as tmp:
        try:
            chunks, figs, notes = pandoc.convert(path, kind, tmp)
        except (RuntimeError, ValueError, KeyError, OSError) as e:
            R["warnings"].append(f"pandoc cannot read it as {kind} ({e}): damaged, or another format")
            return ""
    text = "\n\n".join(chunks)
    R.update(pages=len(paginate(chunks, 2500)), words=len(text.split()), to_transcribe=0,
             figures=len(set(x for x in figs.names.values() if x)),
             headings=sum(bool(re.match(r"^#{1,4} ", c)) for c in chunks))
    if figs.lost:
        R["warnings"].append(f"{len(figs.lost)} images are remote or missing; they stay as links")
    R["warnings"] += notes
    return text


def tree(path, R):
    from .adapters import tree as T
    fs = T.files(path)
    texts = [f.read_text(encoding="utf-8", errors="replace") for f in fs]
    text = "\n\n".join(texts)
    R.update(files=len(fs), pages=len(fs), words=len(text.split()), to_transcribe=0,
             headings=len(re.findall(r"^#{1,4} ", text, re.M)))
    return text


def plan(R, cf):
    """Packets, minutes per phase and the recommended profile keys from what was measured."""
    par = max(1, int(cf.get("parallel") or MEASURED_WITH))
    k = MEASURED_WITH / par
    words, pages = R.get("words", 0), R.get("to_transcribe", 0)
    R["packets"] = math.ceil(words / int(cf.get("words_per_packet") or 2600)) if words else 0
    t, tr = pages / PAGES_MIN * k, words / WORDS_MIN * k
    m = {"transcribe": round(t), "translate": round(tr), "edit": round(tr * EDIT), "review": round(tr * REVIEW),
         "merge_glossary_build": FIXED}
    m["total"] = sum(m.values())
    R["minutes"], R["parallel"] = m, par
    scan, wpp = R.get("scan") or {}, R.get("words_per_page", 0)
    cols = max((scan.get("columns") or (R.get("layout") or {}).get("columns") or [1]))
    dense = cols >= 2 or wpp >= 550 or (scan.get("ocr_conf") or 1) < 0.6 or scan.get("spreads_sampled")
    rec = {"source_type": R["type"], **({"content": "docs"} if R["type"] == "tree" else {}), "transcribe": "auto"}
    if R["type"] == "text-pdf":
        lay = R.get("layer", {})
        dirty = [c for c in lay.get("clean", []) if c is not None and c < 0.88]
        if dirty and len(dirty) * 2 > len(lay.get("clean", [])):
            rec["transcribe"] = "on"
    many = (scan.get("figures_per_page") or 0) >= 2
    rec["view_mode"] = ("tiles" if dense else "full") if pages else cf.get("view_mode", "full")
    rec["pages_per_batch"] = (3 if dense or many else 8 if wpp and wpp < 150 else 5) if pages else cf.get("pages_per_batch", 5)
    R["recommend"] = rec


def warn(R, have):
    s, lay = R.get("scan") or {}, R.get("layout") or {}
    if s.get("ocr_conf") is not None and s["ocr_conf"] < 0.6:
        R["warnings"].append(f"low OCR confidence {s['ocr_conf']} on the sample: old or poor scan; expect slower transcription")
    cols = [c for c in (s.get("columns") or lay.get("columns") or []) if c]
    if len(set(cols)) > 1:
        R["warnings"].append(f"mixed layout: column counts {sorted(set(cols))} across the sample")
    if s.get("spreads_sampled") and s["spreads_sampled"] < len(R.get("sampled", [])):
        R["warnings"].append(f"mixed page shapes: {s['spreads_sampled']} of {len(R['sampled'])} sampled pages look like double-page spreads")
    layer = R.get("layer") or {}
    if R.get("type") == "scan-pdf" and layer.get("pages_with_text"):
        R["warnings"].append(f"{layer['pages_with_text']} pages carry a text layer over the scan (an earlier OCR); it is not used")
    if R.get("type") == "text-pdf" and layer.get("pages_with_text", 0) < R.get("pages", 0):
        R["warnings"].append(f"{R['pages'] - layer['pages_with_text']} pages have no text layer; they go to the workers")
    lang = R.get("language", {})
    if have and lang.get("guess") and lang["guess"] != C.SRC_LANG.split("-")[0]:
        R["warnings"].append(f"the text looks like {lang['guess']}, the profile says source_lang {C.SRC_LANG}")


def show(R):
    out = [f"PROBE source: {R['source']} ({R['type']}, {R.get('pages', '?')} pages"
           + (f", {R['files']} files" if R.get("files") else "") + f", {R['bytes'] // 1024} KB)"]
    lay = R.get("layer")
    if lay and R["type"] in ("text-pdf", "scan-pdf"):
        clean = [c for c in lay["clean"] if c is not None]
        out.append(f"PROBE text layer: {lay['pages_with_text']} of {R['pages']} pages; known words "
                   f"{min(clean):.0%}-{max(clean):.0%} on the sample" if clean else
                   f"PROBE text layer: {lay['pages_with_text']} of {R['pages']} pages")
    if R.get("layout"):
        L = R["layout"]
        out.append(f"PROBE layout: columns {L['columns']} on the sample; {L['images']} images; "
                   f"{L['need_worker_sampled']} of {len(R['sampled'])} sampled pages need a worker"
                   + (f" ({'; '.join(L['reasons'])})" if L["reasons"] else ""))
    if R.get("scan"):
        s = R["scan"]
        out.append(f"PROBE scan: OCR confidence {s['ocr_conf'] if s['ocr_conf'] is not None else 'n/a'} on "
                   f"{len(R['sampled'])} sampled pages; spreads {s['spreads_sampled']}; columns {s['columns']}; "
                   f"figures ~{s['figures_per_page']} per page")
    if R.get("headings") is not None:
        out.append(f"PROBE structure: {R['headings']} headings" + (f", {R['figures']} figures" if "figures" in R else ""))
    lang = R.get("language", {})
    out.append(f"PROBE language: {lang.get('guess') or 'unsure'} ({lang.get('share', 0)} of words among its most frequent)")
    m = R.get("minutes", {})
    out.append(f"PROBE size: ~{R.get('words', 0):,} words; {R.get('to_transcribe', 0)} pages to transcribe; "
               f"{R.get('packets', 0)} translation packets")
    if m:
        out.append(f"PROBE time: ~{m['total']} min with parallel={R['parallel']}: transcribe {m['transcribe']}, "
                   f"translate {m['translate']}, edit {m['edit']}, review {m['review']}, merge+glossary+build "
                   f"{m['merge_glossary_build']} (rates of the first full run: {PAGES_MIN} pages/min, "
                   f"{WORDS_MIN} words/min with {MEASURED_WITH} workers)")
    if R.get("recommend"):
        out.append("PROBE recommend: " + " ".join(f"{k}={v}" for k, v in R["recommend"].items())
                   + ("" if R.get("to_transcribe") else "  (nothing to transcribe: the last two do not matter)"))
        if R["recommend"].get("content") == "docs":
            out.append("PROBE content=docs: each Markdown file is translated and written back under its own path in "
                       "build/tree/, with the folder's other files; no book formats unless the profile lists them")
    out += [f"PROBE warn: {w}" for w in R["warnings"]]
    if R.get("sheet"):
        out.append(f"PROBE sheet: {C.rel(R['sheet'])}  (LOOK: the sampled pages)")
    elif R.get("sampled"):
        out.append("PROBE sheet: none without a work (./mb new NAME --from PATH, then probe again)")
    print("\n".join(out))


def main(argv):
    from . import adapters
    args = [a for a in argv if not a.startswith("--")]
    have = C.HAVE_WS and (C.WS / "profile.yaml").exists()
    if not args and not have:
        sys.exit("usage: ./mb probe PATH   (or select a work whose profile names its source)")
    cf = C.cfg() if have else dict(C.DEFAULTS)
    path = adapters.source(args[0] if args else "")
    kind = adapters.kind(path, cf.get("source_type") if have else "auto")
    size = path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    R = {"source": C.rel(path), "type": kind, "bytes": size, "warnings": []}
    if kind in ("scan-pdf", "text-pdf"):
        text = pdf(path, kind, cf, R, have)
    elif kind == "tree":
        text = tree(path, R)
    else:
        text = document(path, kind, R)
    g, share = guess_lang(text)
    R["language"] = {"guess": g, "share": share}
    plan(R, cf)
    warn(R, have)
    show(R)
    if have:
        C.jsave(C.STATE / "probe.json", R)
        print(f"PROBE wrote {C.rel(C.STATE / 'probe.json')}")
