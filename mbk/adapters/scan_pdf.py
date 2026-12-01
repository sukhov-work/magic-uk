"""Scanned PDF: every page is an image. Render, deskew, split spreads, OCR witness, figure
candidates, annotated views; workers transcribe every page."""
import pathlib, sys
from .. import common as C, ingest as S, ocr
from . import renumber, same_pages

TYPES = ("scan-pdf",)


def is_pdf(path):
    p = pathlib.Path(path)
    if not p.is_file():
        return False
    with open(p, "rb") as f:
        return b"%PDF-" in f.read(1024)


def detect(path):
    return is_pdf(path)


def open_pdf(path):
    """The PDF, or a one-line stop when it is locked or damaged."""
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as e:
        sys.exit(f"ERROR: cannot open {path}: {e}. A password-protected PDF must be unlocked first; "
                 "a damaged one re-saved (for example by printing it to PDF)")


def ingest(path, cf, force=False, spec=""):
    pdf = str(path)
    workers = S.workers(cf)
    n = len(open_pdf(pdf))
    idxs = C.page_range(spec, n) if spec else list(range(n))
    same_pages([i + 1 for i in idxs], force, spec)
    pj = C.STATE / "pages.json"
    plist = C.jload(pj, [])
    if force or not plist or any(not (C.CLEAN / f"{p['id']}.jpg").exists() for p in plist):
        parts = [x for r in S.pool(S._render, [(pdf, i, cf) for i in idxs], workers, "render+deskew") for x in r]
        plist = []
        for i, x in enumerate(parts, 1):
            p = C.pid(i)
            (C.CLEAN / x.pop("tmp")).replace(C.CLEAN / f"{p}.jpg")
            plist.append({"id": p, **x})
        renumber(plist)
        C.jsave(pj, plist)
        for d in (C.OCR, C.CAND, C.VIEW):
            for f in d.glob("p*"):
                f.unlink()
    ids = [p["id"] for p in plist]
    langs, msg = ocr.engine(cf, C.SRC_LANG)
    if msg:
        print(f"  WARN: {msg}", flush=True)
    stats, todo = S.analyze(ids, cf, langs, force)
    S.views(ids, cf, todo, force)
    st = [stats[p] for p in ids if p in stats]
    fails = [s["id"] for s in st if s.get("ocr_err")]
    lowq = [s["id"] for s in st if s["ocr_words"] >= 30 and s["ocr_conf"] < 0.5]
    with open(C.WORK / "pages.tsv", "w", encoding="utf-8") as f:
        f.write("page\tsrc\tocr_words\tocr_conf\tcands\n")
        src = {p["id"]: p["src"] for p in plist}
        for s in st:
            f.write(f"{s['id']}\t{src[s['id']]}\t{s['ocr_words']}\t{s['ocr_conf']}\t{s.get('cands', 0)}\n")
    words = sum(s["ocr_words"] for s in st)
    npdf = len({p["src"] for p in plist})
    print(f"INIT OK: {npdf} PDF pages -> {len(ids)} pages; OCR words ~{words}; "
          f"figure candidates {sum(s.get('cands', 0) for s in st)}; detector {st[0].get('detector', '?') if st else '?'}")
    if len(ids) != npdf:
        print(f"  note: {len(ids) - npdf} double-page spreads were split (config split_spreads)")
    if npdf != n:
        print(f"  note: subset run, PDF pages {plist[0]['src']}-{plist[-1]['src']} of {n}; page ids restart at p0001 (work/pages.tsv maps them)")
    if fails:
        print(f"  WARN: OCR failed on {len(fails)} pages, first error: {stats[fails[0]]['ocr_err']}")
    if lowq:
        print(f"  note: {len(lowq)} pages have low OCR confidence (worst scans): {' '.join(lowq[:12])}")
    print("  next: ./mb status")
