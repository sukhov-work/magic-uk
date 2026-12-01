"""EPUB, DOCX, ODT, RTF, HTML, Markdown and plain text through pandoc. The document becomes
Markdown pages cut at its top headings; each image goes to figures/ under a unique name and
becomes a file= figure line. No transcribe stage and no witness: the pages are done at ingest."""
import base64, binascii, hashlib, json, pathlib, re, subprocess, sys, tempfile, urllib.parse
from .. import common as C
from ..pagecheck import fence
from . import accept, drop_stale, page_text, paginate, remember, unchanged

TYPES = ("epub", "docx", "odt", "rtf", "html", "markdown", "text")
EXT = {".epub": "epub", ".docx": "docx", ".odt": "odt", ".rtf": "rtf", ".html": "html", ".htm": "html",
       ".xhtml": "html", ".md": "markdown", ".markdown": "markdown", ".txt": "text", ".text": "text"}
READER = {"markdown": "markdown-smart", "html": "html"}
MEDIA = ("epub", "docx", "odt", "rtf")
WRITER = ("markdown-smart-simple_tables-multiline_tables-header_attributes-link_attributes-fenced_divs"
          "-native_divs-bracketed_spans-native_spans-raw_attribute")
CUT = "<!--mb:cut-->"
KEEP = (".png", ".jpg", ".jpeg", ".gif", ".svg")
RASTER = (".bmp", ".tif", ".tiff", ".webp")
NOATTR = ["", [], []]
DROP = object()


def kind(path):
    p = pathlib.Path(path)
    return EXT.get(p.suffix.lower(), "") if p.is_file() else ""


def detect(path):
    return bool(kind(path))


def run(args, data=None):
    """pandoc in its sandbox (no network, no reads beyond the input) -> stdout; one-line error on failure."""
    import pypandoc
    r = subprocess.run([pypandoc.get_pandoc_path(), "--sandbox", *args], input=data, capture_output=True)
    if r.returncode:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(err[0] if err else f"pandoc exited with {r.returncode}")
    return r.stdout.decode("utf-8")


def decode(raw):
    """Bytes of a text file -> (text, note). UTF-8, else Windows-1252."""
    try:
        return raw.decode("utf-8-sig"), ""
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace"), "not UTF-8; read as Windows-1252"


def _str(inl):
    out = []
    for x in inl:
        t, c = x["t"], x.get("c")
        if t == "Str":
            out.append(c)
        elif t in ("Space", "SoftBreak", "LineBreak"):
            out.append(" ")
        elif t in ("Code", "Math"):
            out.append(c[1])
        elif t == "Quoted":
            out.append("“" + _str(c[1]) + "”")
        elif t in ("Link", "Image", "Span", "Cite"):
            out.append(_str(c[1]))
        elif t in ("Emph", "Strong", "Underline", "Strikeout", "Superscript", "Subscript", "SmallCaps"):
            out.append(_str(c))
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _str_blocks(bs):
    return " ".join(_str(b["c"]) for b in bs if b["t"] in ("Para", "Plain")).strip()


class Figures:
    """Copies the images of one document into figures/, once each, under content-hash names."""

    def __init__(self, base, media, out):
        self.base, self.media, self.out, self.names, self.lost, self.odd = base, media, out, {}, [], []

    def _bytes(self, url):
        if url.startswith("data:"):
            head, _, data = url.partition(",")
            mime = head[5:].split(";")[0]
            ext = {"image/jpeg": ".jpg", "image/svg+xml": ".svg"}.get(mime, "." + mime.split("/")[-1])
            try:
                return (base64.b64decode(data) if ";base64" in head else urllib.parse.unquote_to_bytes(data)), ext
            except (binascii.Error, ValueError):
                return None, ""
        if re.match(r"^[a-z][a-z0-9+.-]*://|^//", url, re.I):
            return None, ""
        p = pathlib.Path(urllib.parse.unquote(url.split("#")[0].split("?")[0]))
        for root in (self.media, self.base):
            f = (p if p.is_absolute() else root / p).resolve() if root else None
            if f and f.is_file() and f.is_relative_to(root.resolve()):
                return f.read_bytes(), f.suffix.lower()
        return None, ""

    def name(self, url):
        """Image URL in the document -> file name in figures/, or None when it cannot be had."""
        if url in self.names:
            return self.names[url]
        data, ext = self._bytes(url)
        name = None
        if data:
            if ext in RASTER:
                data, ext = _png(data), ".png"
            if data:
                name = f"img-{hashlib.sha256(data).hexdigest()[:12]}{ext or '.bin'}"
                (self.out / name).write_bytes(data)
                if ext not in KEEP:
                    self.odd.append(name)
        if not name:
            self.lost.append(url[:80])
        self.names[url] = name
        return name


def _png(data):
    import io
    from PIL import Image
    try:
        out = io.BytesIO()
        Image.open(io.BytesIO(data)).save(out, "PNG")
        return out.getvalue()
    except Exception:
        return None


def _walk(x, figs):
    """Div and Span unwrapped, HTML comments dropped, header ids cleared, images copied to figures/."""
    if isinstance(x, list):
        out = []
        for y in x:
            if isinstance(y, dict) and y.get("t") in ("Div", "Span"):
                out += _walk(y["c"][1], figs)
                continue
            v = _walk(y, figs)
            if v is not DROP:
                out.append(v)
        return out
    if not isinstance(x, dict) or "t" not in x:
        return x
    t, c = x["t"], x.get("c")
    if t in ("RawBlock", "RawInline") and c[1].lstrip().startswith("<!--"):
        return DROP
    if t == "Header":
        return {"t": t, "c": [c[0], NOATTR, _walk(c[2], figs)]}
    if t == "Image":
        name = figs.name(c[2][0])
        alt = _walk(c[1], figs)
        if name:
            return {"t": "Image", "c": [NOATTR, alt, ["figures/" + name, ""]]}
        label = [{"t": "Str", "c": "[image:"}, {"t": "Space"}] + alt + [{"t": "Str", "c": "]"}]
        return {"t": "Link", "c": [NOATTR, label, [c[2][0], ""]]}
    return x if c is None else {"t": t, "c": _walk(c, figs)}


def _figline(img, cap):
    cap = re.sub(r"\s+", " ", (cap or _str(img["c"][1])).replace("|", "/").replace("]]", "] ]")).strip()
    return {"t": "RawBlock", "c": ["markdown", f"[[FIG file={img['c'][2][0][8:]} | n=- | cap={cap}]]"]}


def _ours(x):
    return x["t"] == "Image" and x["c"][2][0].startswith("figures/")


def _trim(inl):
    out = []
    for x in inl:
        if x["t"] in ("Space", "SoftBreak") and (not out or out[-1]["t"] in ("Space", "SoftBreak", "LineBreak")):
            continue
        out.append(x)
    while out and out[-1]["t"] in ("Space", "SoftBreak", "LineBreak"):
        out.pop()
    return out


def _fence(c):
    attr, code = c
    return {"t": "RawBlock", "c": ["markdown", fence(code, attr[1][0] if attr[1] else "")]}


def _top(blocks):
    """Top-level blocks in page form: figures as figure lines, headings below #### as bold text,
    code blocks fenced."""
    out = []
    for b in blocks:
        t, c = b["t"], b.get("c")
        if t == "Figure":
            imgs = [x for blk in c[2] if blk["t"] in ("Para", "Plain") for x in blk["c"] if _ours(x)]
            cap = _str_blocks(c[1][1])
            out += [_figline(x, cap) for x in imgs] or _top(c[2])
        elif t in ("Para", "Plain"):
            imgs = [x for x in c if _ours(x)]
            rest = _trim([x for x in c if not _ours(x)])
            if rest:
                out.append({"t": "Para", "c": rest})
            out += [_figline(x, "") for x in imgs]
        elif t == "Header" and c[0] > 4:
            out.append({"t": "Para", "c": [{"t": "Strong", "c": c[2]}]})
        elif t == "CodeBlock":
            out.append(_fence(c))
        elif t == "LineBlock":
            out.append({"t": "Para", "c": [y for i, line in enumerate(c) for y in ([{"t": "LineBreak"}] if i else []) + line]})
        else:
            out.append(b)
    return out


def _meta_inl(v):
    t, c = v.get("t"), v.get("c")
    if t == "MetaInlines":
        return c
    if t == "MetaString":
        return [{"t": "Str", "c": c}]
    if t == "MetaBlocks":
        return [x for b in c if b["t"] in ("Para", "Plain") for x in b["c"] + [{"t": "Space"}]][:-1]
    if t == "MetaList":
        out = []
        for i, y in enumerate(c):
            out += ([{"t": "Str", "c": ","}, {"t": "Space"}] if i else []) + _meta_inl(y)
        return out
    return []


def _front(meta, blocks, keys=("subtitle", "author", "date"), html=False):
    """Title, subtitle, author, date and abstract that the reader moved into metadata, back as text.
    An HTML <title> names the browser tab; it is kept only when the body has no top heading."""
    out = []
    title = _meta_inl(meta.get("title", {}))
    first = next((b for b in blocks if b["t"] == "Header"), None)
    shown = any(b["t"] == "Header" and b["c"][0] == 1 for b in blocks) if html else False
    if title and not shown and not (first and _str(first["c"][2]) == _str(title)):
        out.append({"t": "Header", "c": [1, NOATTR, title]})
    for k in keys:
        inl = _meta_inl(meta.get(k, {}))
        if inl:
            out.append({"t": "Para", "c": [{"t": "Emph", "c": inl}] if k == "subtitle" else inl})
    ab = meta.get("abstract", {})
    if ab.get("t") == "MetaBlocks":
        out += ab["c"]
    elif _meta_inl(ab):
        out.append({"t": "Para", "c": _meta_inl(ab)})
    return out


def _text_doc(text, version):
    """Plain text as a pandoc document: paragraphs at blank lines; the line breaks of short-line
    paragraphs (verse, addresses) are kept, wrapped prose is joined."""
    paras = [p for p in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n")) if p.strip()]
    longest = max((len(x.rstrip()) for x in text.splitlines()), default=0)
    blocks = []
    for p in paras:
        lines = [x.strip() for x in p.split("\n") if x.strip()]
        keep = len(lines) > 1 and all(len(x) < 0.7 * longest for x in lines)
        inl = []
        for i, line in enumerate(lines):
            if i:
                inl.append({"t": "LineBreak" if keep else "SoftBreak"})
            for j, w in enumerate(line.split()):
                inl += ([{"t": "Space"}] if j else []) + [{"t": "Str", "c": w}]
        blocks.append({"t": "Para", "c": inl})
    return {"pandoc-api-version": version, "meta": {}, "blocks": blocks}


def convert(path, kind, figdir=None):
    """Source file -> (Markdown chunks, one per top-level block with its notes; Figures; notes for the log).
    Images are written to figdir (figures/ of the work by default)."""
    path = pathlib.Path(path)
    notes = []
    with tempfile.TemporaryDirectory(prefix="mb_media_") as tmp:
        figs = Figures(path.parent, pathlib.Path(tmp) if kind in MEDIA else None, pathlib.Path(figdir or C.FIGS))
        if kind == "text":
            text, why = decode(path.read_bytes())
            version = json.loads(run(["-f", "markdown", "-t", "json"], b""))["pandoc-api-version"]
            doc = _text_doc(text, version)
        elif kind in MEDIA:
            why = ""
            doc = json.loads(run(["-f", kind, "-t", "json", f"--extract-media={tmp}", str(path)]))
        else:
            text, why = decode(path.read_bytes())
            doc = json.loads(run(["-f", READER[kind], "-t", "json"], text.encode("utf-8")))
        if why:
            notes.append(f"{path.name}: {why}")
        body = _walk(doc["blocks"], figs)
        keys = ("subtitle", "author") if kind == "epub" else ("subtitle", "author", "date")
        blocks = _top(_walk(_front(doc.get("meta", {}), body, keys, kind == "html"), figs) + body)
    cut = {"t": "RawBlock", "c": ["markdown", CUT]}
    seq = [y for b in blocks for y in (b, cut)]
    md = run(["-f", "json", "-t", WRITER, "--wrap=none", "--reference-location=block"],
             json.dumps({"pandoc-api-version": doc["pandoc-api-version"], "meta": {}, "blocks": seq}).encode("utf-8"))
    chunks = [x.strip() for x in md.split(CUT) if x.strip()]
    return chunks, figs, notes


def ingest(path, cf, force=False, spec=""):
    want = str(cf.get("source_type") or "auto").lower()
    t = want if want in TYPES else kind(path)
    if unchanged(path, t, force):
        print(f"INIT OK: {path.name} was already read into {len(C.pages())} pages; ./mb init --force reads it again")
        return
    try:
        chunks, figs, notes = convert(path, t)
    except (RuntimeError, ValueError, KeyError, OSError) as e:
        sys.exit(f"ERROR: pandoc could not read {path.name} as {t}: {e}")
    if not chunks:
        sys.exit(f"ERROR: {path.name} has no text that pandoc can read as {t}")
    pages = paginate(chunks, int(cf.get("page_max_words") or 2500))
    ids = [C.pid(i) for i in range(1, len(pages) + 1)]
    drop_stale(ids)
    plist, rows = [], []
    for p, blocks in zip(ids, pages):
        (C.TRX / f"{p}.md").write_text(page_text(p, blocks), encoding="utf-8")
        w = sum(len(b.split()) for b in blocks)
        nf = sum(b.startswith("[[FIG ") for b in blocks)
        plist.append({"id": p, "src": None, "paged": False, "via": t, "words": w})
        rows.append(f"{p}\t{t}\t{w}\t{nf}\tdone")
    C.jsave(C.STATE / "pages.json", plist)
    (C.WORK / "pages.tsv").write_text("page\tvia\twords\tfigs\thow\n" + "\n".join(rows) + "\n", encoding="utf-8")
    bad = accept(ids)
    if bad:
        sys.exit(f"ERROR: {len(bad)} pages written from {path.name} fail check-page: {' '.join(bad)}")
    remember(path, t)
    nnote = len(re.findall(r"^\[\^[^\]]+\]:", "\n".join(chunks), re.M))
    print(f"INIT OK: {t} {path.name} -> {len(ids)} pages, {sum(len(c.split()) for c in chunks)} words, "
          f"{len(set(n for n in figs.names.values() if n))} figures, {nnote} notes, "
          f"{sum(c.startswith(('|', '+-')) for c in chunks)} tables; done at ingest, nothing to transcribe")
    for n in notes:
        print(f"  note: {n}")
    if figs.lost:
        print(f"  WARN: {len(figs.lost)} images could not be read (remote or missing); each stays as a link: "
              + " ".join(figs.lost[:5]))
    if figs.odd:
        print(f"  WARN: {len(figs.odd)} figures are in a format the PDF and FB2 builds may not show: {' '.join(figs.odd[:5])}")
    print("  next: ./mb status")
