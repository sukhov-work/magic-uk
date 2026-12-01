"""build / verify / peek: translated units -> build/book.md -> the formats the profile lists
(pdf by Typst; epub, fb2, docx, html by pandoc; md as is), and for a docs tree build/tree/.
One Markdown source feeds every format, so the formats cannot drift apart."""
import functools, os, pathlib, re, shutil, sys, urllib.parse, zipfile
from . import backends, common as C

SEGLINE = re.compile(r"<!-- s:\S+ -->\n?")
IMGREF = re.compile(r"(!\[(?:[^\]\\]|\\.)*\]\(\s*<?)([^)>\s]+)|(<img\b[^>]*?\bsrc=[\"'])([^\"']+)"
                    r"|(^ {0,3}\[[^\]]+\]:[ \t]*<?)([^\s>]+)", re.M)
IMAGE = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif", ".bmp", ".tif", ".tiff", ".ico")
FMT = "markdown+implicit_figures-citations"
FILES = {"pdf": "book.pdf", "epub": "book.epub", "fb2": "book.fb2", "docx": "book.docx", "html": "book.html", "md": "book.md"}

TYPST_PREAMBLE = r"""
#set document(title: "{title}", author: "{author}")
#set page(paper: "{paper}", margin: (x: {mx}, top: {mt}, bottom: {mb}), numbering: "1", number-align: center)
#set text(font: {fonts}, size: {size}pt, lang: "{lang}"{region}, hyphenate: true)
#set par(justify: true, leading: 0.62em, first-line-indent: 0pt, spacing: 0.85em)
#show heading: set text(hyphenate: false)
#show heading: set par(justify: false)
#show heading.where(level: 1): it => {{ pagebreak(weak: true); v(1.2em); align(center, text(size: 1.45em, weight: "bold", it.body)); v(0.9em) }}
#show heading.where(level: 2): it => {{ v(0.9em); block(breakable: false, text(size: 1.2em, weight: "bold", it.body)); v(0.3em) }}
#show heading.where(level: 3): it => {{ v(0.5em); block(breakable: false, text(size: 1.05em, weight: "bold", it.body)) }}
#show heading.where(level: 4): it => {{ v(0.3em); text(weight: "bold", style: "italic", it.body) }}
#set figure(numbering: none, gap: 0.6em)
#show figure.caption: it => text(size: 0.88em, style: "italic", it.body)
#show figure: set block(breakable: false)
#show figure.where(kind: image): it => {{ v(0.4em); it; v(0.4em) }}
#set image(fit: "contain")
#show image: it => layout(sz => {{
  let m = measure(it)
  let mw = sz.width * 0.86
  let mh = {maxfig}
  if m.width > 0pt and m.height > 0pt {{
    let k = calc.min(1.0, mw / m.width, mh / m.height)
    box(width: m.width * k, height: m.height * k, it)
  }} else {{ it }}
}})
#show quote.where(block: true): it => block(inset: (left: 1em, y: 0.3em), stroke: (left: 1.5pt + luma(140)), it.body)
#set table(inset: 5pt, stroke: 0.4pt + luma(120))
#let horizontalrule = align(center, block(spacing: 1em, line(length: 30%, stroke: 0.5pt)))
#set footnote.entry(separator: line(length: 25%, stroke: 0.4pt))

#align(center + horizon)[
  #set par(justify: false)
  #text(size: 1.9em, weight: "bold", hyphenate: false)[{title_markup}]
  #v(1.2em)
  #text(size: 1.15em)[{author_markup}]
  #v(3em)
  #text(size: 0.9em, style: "italic")[{colophon_markup}]
]
#pagebreak()
#outline(title: {toc}, depth: 2, indent: 1em)
#pagebreak()
"""

CSS = """
body { line-height: 1.45; }
h1 { text-align: center; margin: 2em 0 1em; page-break-before: always; }
h2 { margin: 1.6em 0 0.5em; } h3 { margin: 1.2em 0 0.4em; }
p { margin: 0 0 0.7em; }
p:has(+ figure) { page-break-after: avoid; break-after: avoid; }
figure { margin: 1em 0; text-align: center; page-break-inside: avoid; break-inside: avoid; page-break-before: avoid; break-before: avoid; }
figure img, img { max-width: 100%; max-height: 80vh; height: auto; }
figcaption { font-size: 0.9em; font-style: italic; margin-top: 0.4em; }
blockquote { margin: 0.8em 0 0.8em 1em; padding-left: 0.8em; border-left: 2px solid #888; }
table { border-collapse: collapse; margin: 1em auto; } td, th { border: 1px solid #777; padding: 0.25em 0.5em; }
"""


def _typ_escape(s):
    return re.sub(r"([\\#$*_@<>\[\]`~])", r"\\\1", s)


def _alt(cap):
    """A caption as the text of a Markdown image: brackets escaped, on one line."""
    return re.sub(r"([\[\]])", r"\\\1", cap).replace("\n", " ")


def formats(cf=None):
    """Formats to build, from the profile. A docs tree builds only those its profile.yaml lists itself."""
    cf = cf or C.cfg()
    if cf["content"] == "docs" and "formats" not in C._raw:
        return []
    return [str(f).strip().lower() for f in cf["formats"] or []]


def outputs(cf=None):
    """What a complete build leaves in build/."""
    cf = cf or C.cfg()
    out = [C.BUILD / FILES[f] for f in formats(cf) if f in FILES]
    return out + ([C.BUILD / "tree"] if cf["content"] == "docs" else [])


def assemble(allow_missing=False):
    """Units -> one Markdown file with pandoc metadata. Returns (path, n_figures, units not translated).
    A unit counts only when its marker says it is translated (backends.done); with allow_missing the others go in
    from the source."""
    cf = C.cfg()
    parts, nfig, missing = [], 0, []
    for u in C.units():
        f = C.OUT / f"{u['id']}.md"
        if not backends.done("translate", u["id"]):
            missing.append(u["id"])
            if not allow_missing:
                continue
            f = C.SRC / f"{u['id']}.md"
        for seg in C.segments(f).values():
            d = C.parse_fig(seg)
            if d:
                fn = d.get("file", "")
                if not (C.FIGS / fn).exists():
                    print(f"  WARN: figure file missing: figures/{fn}")
                    continue
                parts.append(f"![{_alt(d.get('cap', ''))}](figures/{fn})")
                nfig += 1
            else:
                if seg.lstrip().startswith("#"):  # keep difficulty stars on the line of the title
                    seg = re.sub(r" (?=\u2605)", "\u00a0", seg)
                parts.append(seg)
    y = lambda s: str(s).replace("\\", "\\\\").replace('"', '\\"')
    meta = f'---\ntitle: "{y(cf["title"])}"\n' + (f'author: "{y(cf["author"])}"\n' if cf["author"] else "") + f"lang: {C.TGT_LANG}\n---\n\n"
    C.BUILD.mkdir(exist_ok=True)
    md = C.BUILD / "book.md"
    md.write_text(meta + "\n\n".join(parts) + "\n", encoding="utf-8")
    _one_title(parts, str(cf["title"] or ""))
    return md, nfig, missing


def _one_title(parts, title):
    """WARN when the work's only top-level heading and the profile's title are two forms of one title (case aside)."""
    tops = [p[2:].strip() for p in parts if p.startswith("# ") and "\n" not in p.strip()]
    norm = lambda s: " ".join(s.split()).casefold()
    if norm(title) and len(tops) == 1 and norm(tops[0]) != norm(title):
        print(f"  WARN: the work's one top-level heading «{tops[0]}» and the profile's title «{title}» differ. "
              "If that heading is the work's own title, write it one way (a pos=title row in the glossary, "
              "the same text in profile.yaml); if it is a chapter heading, ignore this")


def _stick_to_figures(body):
    """A short paragraph directly before a drawing stays on the page of that drawing (a step and its figure)."""
    lines = body.split("\n")
    for i, line in enumerate(lines):
        if not line.strip() or len(line) > 600 or line.startswith(("=", "#box(", "#figure(", "#block(", "<", "-", "+", "/", "#quote", "]", ")")):
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines) and lines[j].startswith(("#box(image(", "#figure(")) and j - i <= 2 \
                and (i == 0 or not lines[i - 1].strip()):
            lines[i] = "#block(sticky: true)[" + line + "]"
    return "\n".join(lines)


def _link_figures():
    """build/figures points at the work's figures, so book.md and book.typ resolve from build/."""
    link = C.BUILD / "figures"
    if link.exists() or link.is_symlink():
        return
    C.FIGS.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(C.FIGS, target_is_directory=True)
    except OSError:
        shutil.copytree(C.FIGS, link)


def build_pdf(md, cf):
    import pypandoc, typst
    body = pypandoc.convert_file(str(md), "typst", format=FMT, extra_args=["--wrap=none"])
    body = _stick_to_figures(body)
    a5 = str(cf["paper"]).lower() == "a5"
    ty = C.typography()
    fonts = [str(f) for f in ty.get("fonts") or ["DejaVu Sans"]]
    lang, _, region = C.TGT_LANG.partition("-")
    mh = float(cf["figure_max_height_mm"] or 0)
    pre = TYPST_PREAMBLE.format(
        title=cf["title"].replace('"', "'"), author=str(cf["author"]).replace('"', "'"),
        paper=str(cf["paper"]).lower(), mx="14mm" if a5 else "24mm", mt="15mm" if a5 else "24mm",
        mb="17mm" if a5 else "26mm", size=cf["font_size_pt"],
        maxfig=f"{mh:g}mm" if mh > 0 else ("88mm" if a5 else "125mm"),
        fonts="(" + ", ".join(f'"{f}"' for f in fonts) + ("," if len(fonts) == 1 else "") + ")",
        lang=lang, region=f', region: "{region}"' if len(region) == 2 else "",
        toc=f"[{_typ_escape(str(ty['toc_title']))}]" if ty.get("toc_title") else "auto",
        title_markup=_typ_escape(cf["title"]), author_markup=_typ_escape(str(cf["author"])),
        colophon_markup=_typ_escape(str(cf["colophon"])))
    typ = C.BUILD / "book.typ"
    typ.write_text(pre + "\n" + body, encoding="utf-8")
    _link_figures()
    typst.compile(str(typ), output=str(C.BUILD / "book.pdf"), root=str(C.WS), font_paths=[str(C.FONTS)])


def _cover(cf):
    """Optional cover for EPUB/FB2 from a scan page (config cover_page = PDF page number, 0 = none)."""
    n = int(cf.get("cover_page") or 0)
    src = next((C.CLEAN / f"{p['id']}.jpg" for p in C.jload(C.STATE / "pages.json", []) if p.get("src") == n), None)
    if n <= 0 or not src or not src.exists():
        return None
    from PIL import Image
    im = Image.open(src).convert("RGB")
    im.thumbnail((1200, 1600))
    out = C.BUILD / "cover.jpg"
    im.save(out, quality=85)
    return out


def _pandoc(md, to, name, args):
    import pypandoc
    pypandoc.convert_file(str(md), to, format=FMT, outputfile=str(C.BUILD / name),
                          extra_args=[f"--resource-path={C.WS}", "--wrap=none"] + args)


def _toc():
    t = C.typography().get("toc_title") or _contents()
    return ["--toc", "--toc-depth=2"] + (["--metadata", f"toc-title={t}"] if t else [])


@functools.lru_cache(maxsize=None)
def _contents():
    """'Contents' in pandoc's own translations for the target language, '' when it has none. Pandoc's epub, docx
    and html writers do not apply it themselves: without a toc-title they show the book's title, English or nothing."""
    import pypandoc, subprocess, yaml
    lang, _, region = C.TGT_LANG.partition("-")
    for code in ([f"{lang}-{region.upper()}"] if region else []) + [lang]:
        r = subprocess.run([pypandoc.get_pandoc_path(), "--print-default-data-file", f"translations/{code}.yaml"],
                           capture_output=True)
        if r.returncode == 0:
            return str((yaml.safe_load(r.stdout.decode("utf-8")) or {}).get("Contents") or "")
    return ""


def _css():
    css = C.BUILD / "book.css"
    css.write_text(CSS, encoding="utf-8")
    return css


def build_epub(md, cf):
    cover = _cover(cf)
    _pandoc(md, "epub3", "book.epub", _toc() + ["--split-level=1", f"--css={_css()}"]
            + ([f"--epub-cover-image={cover}"] if cover else []))


def build_fb2(md, cf):
    cover = _cover(cf)
    _pandoc(md, "fb2", "book.fb2", ["--metadata", f"cover-image={cover}"] if cover else [])
    with zipfile.ZipFile(C.BUILD / "book.fb2.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(C.BUILD / "book.fb2", "book.fb2")


def build_docx(md, cf):
    _pandoc(md, "docx", "book.docx", _toc())


def build_html(md, cf):
    _pandoc(md, "html5", "book.html", _toc() + ["--standalone", "--embed-resources", f"--css={_css()}"])


def build_md(md, cf):
    _link_figures()


BUILDERS = {"pdf": build_pdf, "epub": build_epub, "fb2": build_fb2, "docx": build_docx, "html": build_html, "md": build_md}


def build_tree(allow_missing=False):
    """content: docs -> build/tree/<file> for each source file, from its target units, segment ids removed.
    Figures are copied to build/tree/figures/ and linked relative to the file. The source folder's other files
    (empty files, files that are not Markdown) are copied unchanged, and every image a file links to is copied
    too, so the tree stands on its own."""
    us = C.units()
    nofile = [u["id"] for u in us if not u.get("file")]
    if nofile:
        raise ValueError(f"state/units.json names no source file for {' '.join(nofile[:10])}; run ./mb merge")
    tree = C.BUILD / "tree"
    shutil.rmtree(tree, ignore_errors=True)
    root = _source_root()
    files = {}
    for u in us:
        p = pathlib.PurePosixPath(u["file"])
        if p.is_absolute() or ".." in p.parts:
            raise ValueError(f"{u['id']}: file {u['file']} is not inside the source tree")
        f = C.OUT / f"{u['id']}.md"
        done = backends.done("translate", u["id"]) or not allow_missing
        files.setdefault(str(p), []).append(f if done else C.SRC / f"{u['id']}.md")
    for name, fs in files.items():
        dest = tree / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        blocks = [_tree_block(s, tree, dest, root) for f in fs for s in C.segments(f).values()]
        dest.write_text("\n\n".join(b for b in blocks if b is not None) + "\n", encoding="utf-8")
    if root:
        from .adapters.tree import skipped
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root).as_posix()
            if f.is_file() and rel not in files and not skipped(root, f):
                (tree / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, tree / rel)
    return len(files)


def _source_root():
    """The folder init read (work/ingest.json), else the profile's source; None when it is not a folder.
    adapters.source() stops the build when the profile names no source and ignores a PATH given to init."""
    done = C.jload(C.WORK / "ingest.json", {}).get("source")
    src = str(C.cfg()["source"] or "")
    p = C.ENGINE / done if done else C.WS / src if src else None
    return p.resolve() if p and p.is_dir() else None


def _tree_block(seg, tree, dest, root=None):
    """One block as the tree file shows it; a figure line becomes an image link, None when its file is missing.
    The images a block links to are copied from the source folder (see _carry)."""
    d = C.parse_fig(seg)
    if not d:
        if not root or seg.lstrip(" ").startswith(("```", "~~~")):
            return seg
        here = (root / dest.relative_to(tree)).parent
        return IMGREF.sub(lambda m: next(m.group(i) + _carry(m.group(i + 1), here, root, tree, dest)
                                         for i in (1, 3, 5) if m.group(i) is not None), seg)
    fn = d.get("file", "")
    if not (C.FIGS / fn).exists():
        print(f"  WARN: figure file missing: figures/{fn}")
        return None
    (tree / "figures").mkdir(exist_ok=True)
    shutil.copy2(C.FIGS / fn, tree / "figures" / fn)
    return f"![{_alt(d.get('cap', ''))}]({os.path.relpath(tree / 'figures' / fn, dest.parent)})"


def _carry(url, here, root, tree, dest):
    """An image link of a tree file whose file exists: the image goes to the same place in the tree; one outside
    the source folder goes to build/tree/figures/ and the link follows it. -> the link as the file shows it."""
    path = urllib.parse.unquote(url.split("#")[0].split("?")[0])
    if re.match(r"[a-z][a-z0-9+.-]*:|/", url, re.I) or pathlib.PurePosixPath(path).suffix.lower() not in IMAGE:
        return url
    f = (here / path).resolve()
    if not f.is_file():
        return url
    try:
        out, link = tree / f.relative_to(root), url
    except ValueError:
        out = tree / "figures" / f.name
        link = pathlib.Path(os.path.relpath(out, dest.parent)).as_posix()
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(f, out)
    return link


def _html_text(html):
    """Visible text of an HTML or XHTML document, without scripts, styles and code."""
    from html.parser import HTMLParser
    parts, skip, p = [], [], HTMLParser()
    p.handle_starttag = lambda tag, attrs: skip.append(tag) if tag in ("script", "style", "code", "pre") else None
    p.handle_endtag = lambda tag: skip.pop() if skip and skip[-1] == tag else None
    p.handle_data = lambda data: None if skip else parts.append(data)
    p.feed(html)
    return " ".join(parts)


def _md_text(s):
    s = re.sub(r"(?ms)^(```|~~~).*?^\1\s*$", " ", s)
    s = re.sub(r"`[^`\n]*`|\]\([^)]*\)|<!--.*?-->", " ", s, flags=re.S)
    return s


def _read_pdf(path, nfig):
    import pypdfium2 as pdfium
    d = pdfium.PdfDocument(str(path))
    n = len(d)
    text = "\n".join(d[i].get_textpage().get_text_range() for i in range(n))
    return text, ["fewer than 3 pages"] if n < 3 else [], f"{n} pages"


def _read_epub(path, nfig):
    with zipfile.ZipFile(path) as z:
        probs = ["corrupt zip entry"] if z.testzip() is not None else []
        if z.read("mimetype") != b"application/epub+zip":
            probs.append("bad mimetype")
        names = z.namelist()
        imgs = [x for x in names if x.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp")) and "cover" not in x.lower()]
        text = " ".join(_html_text(z.read(x).decode("utf-8", "replace")) for x in names if x.endswith((".xhtml", ".html")))
    if len(imgs) < nfig:
        probs.append(f"{len(imgs)} images, expected {nfig}")
    return text, probs, f"{len(imgs)} images"


def _read_fb2(path, nfig):
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
    bins = root.findall(f"{ns}binary")
    probs = [] if root.findall(f".//{ns}section") else ["no sections"]
    if len(bins) < nfig:
        probs.append(f"{len(bins)} embedded images, expected at least {nfig}")
    if not (C.BUILD / "book.fb2.zip").exists():
        probs.append("book.fb2.zip is missing")
    text = " ".join(" ".join(b.itertext()) for b in root.findall(f"{ns}body"))
    return text, probs, f"{len(bins)} images"


def _read_docx(path, nfig):
    import xml.etree.ElementTree as ET
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as z:
        probs = ["corrupt zip entry"] if z.testzip() is not None else []
        root = ET.fromstring(z.read("word/document.xml"))
        imgs = [x for x in z.namelist() if x.startswith("word/media/")]
    if len(imgs) < nfig:
        probs.append(f"{len(imgs)} images, expected {nfig}")
    return " ".join(t.text or "" for t in root.iter(f"{w}t")), probs, f"{len(imgs)} images"


def _read_html(path, nfig):
    s = path.read_text(encoding="utf-8")
    n = len(re.findall(r"<img\b", s))
    return _html_text(s), [f"{n} images, expected {nfig}"] if n < nfig else [], f"{n} images"


def _read_md(path, nfig):
    s = path.read_text(encoding="utf-8")
    refs = re.findall(r"^!\[.*\]\(([^)\s]+)\)\s*$", s, re.M)
    gone = [r for r in refs if not (path.parent / r).exists()]
    return _md_text(s), [f"{len(gone)} figures not found, first {gone[0]}"] if gone else [], f"{len(refs)} figures"


def _read_tree(path, nfig):
    want = sorted({u.get("file") or "" for u in C.units()})
    gone = [f for f in want if not (path / f).is_file()]
    texts = [(path / f).read_text(encoding="utf-8") for f in want if f not in gone]
    probs = [f"{len(gone)} files missing, first {gone[0]}"] if gone else []
    if any(SEGLINE.search(t) for t in texts):
        probs.append("segment-id comments left in the files")
    return _md_text("\n".join(texts)), probs, f"{len(want) - len(gone)} files"


READERS = {"pdf": _read_pdf, "epub": _read_epub, "fb2": _read_fb2, "docx": _read_docx, "html": _read_html, "md": _read_md}


def verify(argv=()):
    """Open each built output the way a reader would and read its text back; print VERIFY OK or VERIFY FAIL.
    The text must be mostly in the pack's script, unless units were shipped untranslated."""
    from . import lang
    cf = C.cfg()
    left = [u["id"] for u in C.units() if not backends.done("translate", u["id"])]
    script = str(C.typography().get("script") or "")
    check = script in lang.SCRIPTS and not left
    probs, info = [], []
    nfig = len(re.findall(r"^!\[", (C.BUILD / "book.md").read_text(encoding="utf-8"), re.M)) if (C.BUILD / "book.md").exists() else 0
    jobs = [(f, C.BUILD / FILES[f], READERS[f]) for f in formats(cf) if f in FILES]
    if cf["content"] == "docs":
        jobs.append(("tree", C.BUILD / "tree", _read_tree))
    for name, path, read in jobs:
        try:
            if not path.exists():
                raise FileNotFoundError("not built")
            text, bad, what = read(path, 0 if name == "tree" else nfig)
            if not text.strip():
                bad.append("no text could be read back")
            elif check and lang.script(text) != script:
                bad.append(f"most letters are in the {lang.script(text) or 'no'} script, not {script}")
            probs += [f"{path.name}: {b}" for b in bad]
            size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else path.stat().st_size
            info.append(f"build/{path.name} ({what}, {size // 1024} KB)")
        except Exception as e:
            probs.append(f"{path.name}: {type(e).__name__}: {e}")
    if script and not check:
        info.append(f"script {script} not checked" + (f": {len(left)} units left in the source language" if left else ""))
    if not jobs:
        probs.append("nothing to verify: formats is empty")
    if probs:
        print("VERIFY FAIL: " + "; ".join(probs))
        sys.exit(1)
    print("VERIFY OK: " + ", ".join(info))


def main(argv):
    cf = C.cfg()
    allow = "--allow-missing" in argv
    fm = formats(cf)
    bad = [f for f in fm if f not in FILES]
    if bad:
        sys.exit(f"ERROR: formats lists {', '.join(bad)}; known formats: {', '.join(FILES)}")
    jobs = fm + (["tree"] if cf["content"] == "docs" else [])
    if not jobs:
        sys.exit("ERROR: formats in profile.yaml lists nothing to build")
    md, nfig, missing = assemble(allow)
    if missing and not allow:
        sys.exit(f"ERROR: {len(missing)} units have no translation that passes check-unit: {' '.join(missing[:20])}\n"
                 "  translate or repair them, or run ./mb build --allow-missing to ship those units in the source language")
    errs = []
    for name in jobs:
        try:
            build_tree(allow) if name == "tree" else BUILDERS[name](md, cf)
        except Exception as e:
            errs.append(f"{name}: {type(e).__name__}: {str(e)[:1500]}")
    if errs:
        print("BUILD FAILED:\n  " + "\n  ".join(errs))
        print("  build/book.md and build/book.typ are kept for debugging")
        sys.exit(1)
    print(f"BUILD OK: {' '.join(jobs)}; {nfig} figures" + (f"; {len(missing)} units left in the source language: "
                                                             f"{' '.join(missing)}" if missing else ""))
    verify()


def _page_images(path):
    """(page count, page index -> PIL image) of a PDF, or of the page images init rendered; None when there are none."""
    from PIL import Image
    if path.is_file() and path.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(str(path))
        return len(doc), lambda i: doc[i].render(scale=2).to_pil()
    imgs = [C.CLEAN / f"{p}.jpg" for p in C.pages()]
    if imgs and all(f.exists() for f in imgs):
        return len(imgs), lambda i: Image.open(imgs[i])
    return None


def peek(argv):
    """Contact sheet of up to 6 pages of the source or of the built PDF, for the orchestrator's eye check."""
    what = argv[0] if argv else ""
    if what not in ("input", "build"):
        sys.exit("usage: ./mb peek input|build [A-B]   (at most 6 pages per sheet)")
    if what == "build":
        path = C.BUILD / "book.pdf"
        if not path.exists():
            sys.exit(f"ERROR: {C.rel(path)} not found (is pdf in formats, and has ./mb build run?)")
    else:
        from .adapters import source
        path = source()
    pages = _page_images(path)
    if not pages:
        print(f"PEEK: {C.rel(path)} cannot be shown as pages (source_type {C.cfg()['source_type']}); "
              f"read the page files in {C.rel(C.TRX)} instead")
        return
    n, render = pages
    from PIL import Image
    idxs = C.page_range(argv[1] if len(argv) > 1 else f"1-{min(6, n)}", n)[:6]
    ims = []
    for i in idxs:
        im = render(i).convert("RGB")
        im.thumbnail((640, 900))
        ims.append(im)
    cols = min(3, len(ims))
    sheet = Image.new("RGB", (cols * 650, ((len(ims) + cols - 1) // cols) * 910), (200, 200, 200))
    for k, im in enumerate(ims):
        sheet.paste(im, ((k % cols) * 650 + 5, (k // cols) * 910 + 5))
    C.CONTACT.mkdir(parents=True, exist_ok=True)
    out = C.CONTACT / f"peek_{what}_{idxs[0] + 1}-{idxs[-1] + 1}.jpg"
    sheet.save(out, quality=85)
    print(f"LOOK  Read {C.rel(out)}  ({what} pages {idxs[0] + 1}-{idxs[-1] + 1} of {n})")
