"""init through each source adapter, on synthetic sources generated here: a drawn scan, a Typst
text PDF, documents written by pandoc, plain text, and a folder of Markdown files."""
import json, os, pathlib, re, subprocess, sys, tempfile
os.environ["MB_WORK"] = tempfile.mkdtemp(prefix="mb_pure_")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import pytest
from conftest import ENGINE, make_workspace, mb

PROSE = [
    "This is the first trick I teach, because it rewards a light touch more than fast fingers. A spectator "
    "chooses a card, loses it in the deck, and watches it rise to the top three times.",
    "Hold the deck face down in the left hand. Lift about half the cards with the right hand and ask the "
    "spectator to replace the chosen card. As the halves come together, keep a break with the left little finger.",
    "Now perform a double lift and show the wrong card. Turn the two cards face down as one and deal the top "
    "card to the table. Snap your fingers and turn over the tabled card. It is the chosen card.",
    "Patter is not decoration. It tells the audience where to look and when to relax. Write it down, read it "
    "aloud, and cut every sentence that you would not say to a friend over dinner.",
    "Practise in front of a mirror for fifteen minutes a day. After a week the sleight of hand will feel like a "
    "habit and you can give your attention to the people in front of you instead of your hands.",
]


def text(n):
    return " ".join(PROSE[i % len(PROSE)] for i in range(n))


def profile(ws, **kv):
    with open(ws / "profile.yaml", "a", encoding="utf-8") as f:
        for k, v in kv.items():
            f.write(f"{k}: {v}\n")


def pages_tsv(ws):
    rows = (ws / "work" / "pages.tsv").read_text(encoding="utf-8").splitlines()
    head = rows[0].split("\t")
    return [dict(zip(head, r.split("\t"))) for r in rows[1:]]


# ---------- scanned PDF ----------

def scan_pdf(path):
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype(str(ENGINE / "fonts" / "DejaVuSans.ttf"), 30)
    im = Image.new("L", (1650, 2400), 244)
    d = ImageDraw.Draw(im)
    words, y, line = text(3).split(), 200, ""
    for w in words + [None]:
        if w is None or d.textlength(line + " " + w, font=f) > 1300:
            d.text((170, y), line, fill=25, font=f)
            y, line = y + 46, w or ""
        else:
            line = (line + " " + w).strip()
    d.rectangle([500, 1300, 1150, 1900], outline=20, width=6)
    d.ellipse([600, 1400, 1050, 1800], outline=20, width=6)
    im.convert("RGB").save(path, "PDF", resolution=200.0)


def test_scan_without_ocr_engine_runs_as_before(workspace):
    scan_pdf(workspace / "input" / "book.pdf")
    profile(workspace, detector="cv", ocr_engine="none")
    out = mb(workspace, "init")
    assert "WARN: ocr_engine=none" in out
    assert re.search(r"INIT OK: 1 PDF pages -> 1 pages; OCR words ~0; figure candidates \d+; detector cv", out)
    w = workspace / "work"
    assert (w / "clean" / "p0001.jpg").exists() and (w / "view" / "p0001_b.jpg").exists()
    assert (w / "pages.tsv").read_text().splitlines()[0] == "page\tsrc\tocr_words\tocr_conf\tcands"
    assert json.loads((workspace / "state" / "pages.json").read_text())[0]["src"] == 1
    assert not (w / "ocr" / "p0001.json").exists()


def test_ocr_language_codes_map_to_vision_tags():
    from mbk import ocr
    have = ["en-US", "fr-FR", "de-DE", "pt-BR", "zh-Hans", "zh-Hant", "ru-RU", "uk-UA", "vi-VT", "nb-NO", "no-NO"]
    assert ocr.tags(["en", "de-at", "pt-pt", "zh-tw", "zh", "uk", "vi", "nb", "xx"], have) == \
        (["en-US", "de-DE", "pt-BR", "zh-Hant", "zh-Hans", "uk-UA", "vi-VT", "nb-NO"], ["xx"])
    assert ocr.tags(["fr-FR"], have) == (["fr-FR"], [])


def vision():
    from mbk import ocr
    return ocr.available() and bool(ocr.supported())


@pytest.mark.skipif(not vision(), reason="Apple Vision is not available here")
def test_scan_with_vision_reads_in_the_profile_language(tmp_path):
    ws = make_workspace(tmp_path / "w", ocr_languages=["en"], detector="cv")
    scan_pdf(ws / "input" / "book.pdf")
    out = mb(ws, "init")
    lines = json.loads((ws / "work" / "ocr" / "p0001.json").read_text())["lines"]
    assert lines and "light touch" in " ".join(l["t"] for l in lines)
    assert "INIT OK" in out
    other = make_workspace(tmp_path / "x", ocr_languages=["xx"], detector="cv")
    scan_pdf(other / "input" / "book.pdf")
    out = mb(other, "init")
    assert "Apple Vision does not read xx" in out and "Traceback" not in out


# ---------- PDF with a text layer ----------

TYP = """#set page(paper: "a5", margin: 18mm, numbering: "– 1 –", header: align(right, text(8pt)[The Rising Guest]))
#set text(font: "DejaVu Sans", size: 10pt)
#set par(justify: true, first-line-indent: 1em, spacing: 0.65em)
#show heading.where(level: 1): set text(size: 18pt)
#show heading.where(level: 2): set text(size: 13pt)
= Chapter One
{p1}

{p2}

== The Method
{long}
#pagebreak()
== Two Columns
#columns(2)[{cols}]
#pagebreak()
== A Picture
{p1}
#image("pic.png", width: 50%)
{p2}
#pagebreak()
== Notes
{p1}#footnote[{note}] {p2}
#pagebreak()
== A Grid
#grid(columns: (1fr, 1fr), gutter: 14pt, [{long2}], [{p1}])
#pagebreak()
== A Small Picture
{p1} #image("pic.png", width: 10mm) {p2}
#pagebreak()
== Strokes
{p1}
#box(width: 60mm, height: 30mm)[#for i in range(40) [#place(dx: i * 1.4mm, dy: 2mm, line(length: 8mm, angle: 60deg))]]
{p2}
"""


def text_pdf(folder):
    import typst
    from PIL import Image
    Image.new("RGB", (300, 200), (30, 90, 160)).save(folder / "pic.png")
    src = TYP.format(p1=PROSE[0], p2=PROSE[1], long=text(14), cols=text(9), note=PROSE[3], long2=text(4))
    (folder / "book.typ").write_text(src, encoding="utf-8")
    typst.compile(str(folder / "book.typ"), output=str(folder / "book.pdf"), font_paths=[str(ENGINE / "fonts")])
    return folder / "book.pdf"


def test_text_pdf_writes_simple_pages_and_leaves_the_rest(workspace):
    text_pdf(workspace / "input")
    profile(workspace, source="input/book.pdf", detector="cv")
    out = mb(workspace, "init")
    assert "INIT OK: text PDF" in out
    rows = pages_tsv(workspace)
    how = {r["page"]: (r["how"], r["reason"]) for r in rows}
    assert how["p0001"] == ("layer", "simple") and how["p0002"] == ("layer", "simple")
    assert how["p0003"][1] == "2 columns" and how["p0004"][1] == "1 images"
    assert how["p0005"][0] == "transcribe" and "small print" in how["p0005"][1]
    assert how["p0006"][0] == "transcribe" and "side by side" in how["p0006"][1], "a short right column is still a column"
    assert how["p0007"] == ("transcribe", "1 images"), "a small picture is still a figure"
    assert how["p0008"][0] == "transcribe" and "40 drawn shapes" in how["p0008"][1]
    w = workspace / "work"
    p1 = (w / "en" / "p0001.md").read_text()
    assert p1.startswith("<!-- page p0001 | printed 1 | starts_mid no | ends_mid yes -->\n# Chapter One\n\n")
    assert "\n\n## The Method\n\n" in p1 and "Rising Guest" not in p1 and PROSE[1] in p1
    assert (w / "en" / "p0002.md").read_text().startswith("<!-- page p0002 | printed 2 | starts_mid yes")
    assert json.loads((w / "en" / "p0001.ok").read_text())["sha"]
    for p in ("p0003", "p0004", "p0005", "p0006"):
        assert not (w / "en" / f"{p}.md").exists()
        assert (w / "clean" / f"{p}.jpg").exists() and (w / "view" / f"{p}_a.jpg").exists()
    wit = json.loads((w / "ocr" / "p0004.json").read_text())
    assert any("Picture" in l["t"] for l in wit["lines"]) and all(l["c"] == 1.0 for l in wit["lines"])
    assert "y" in (w / "ocr" / "p0004.txt").read_text()
    assert any(c["src"] == "pdf" for c in json.loads((w / "cand" / "p0004.json").read_text()))
    plist = json.loads((workspace / "state" / "pages.json").read_text())
    assert [p["via"] for p in plist] == ["layer", "layer"] + ["transcribe"] * 6
    out = mb(workspace, "merge", "--allow-missing")
    unit = (workspace / "src" / "en" / "u001.md").read_text()
    words = re.findall(r"[a-z]+", unit.split("## The Method")[1])
    assert len(words) > 300, "the paragraph that runs onto page 2 is joined into one block"


def test_text_pdf_transcribe_off_and_on(tmp_path):
    off = make_workspace(tmp_path / "off")
    text_pdf(off / "input")
    (off / "profile.yaml").write_text((off / "profile.yaml").read_text() + "source: input/book.pdf\ntranscribe: off\n")
    out = mb(off, "init")
    assert "8 written from the text layer and done, 0 left to transcribe" in out
    assert "drawn shapes or rules" in out and "p0008" in out
    p4 = (off / "work" / "en" / "p0004.md").read_text()
    assert "[[FIG file=p0004-img1.png | n=- | cap=]]" in p4 and (off / "figures" / "p0004-img1.png").exists()
    on = make_workspace(tmp_path / "on", detector="cv")
    text_pdf(on / "input")
    (on / "profile.yaml").write_text((on / "profile.yaml").read_text() + "source: input/book.pdf\ntranscribe: on\n")
    out = mb(on, "init")
    assert "0 written from the text layer and done, 8 left to transcribe" in out


def test_auto_tells_a_text_pdf_from_a_scan(tmp_path):
    a = make_workspace(tmp_path / "a", detector="cv", ocr_engine="none")
    text_pdf(a / "input")
    assert "INIT OK: text PDF" in mb(a, "init", "input/book.pdf")
    assert "INIT OK: text PDF" in mb(a, "init", "--force", os.path.relpath(a / "input" / "book.pdf", ENGINE))
    b = make_workspace(tmp_path / "b", detector="cv", ocr_engine="none")
    scan_pdf(b / "input" / "scan.pdf")
    assert "INIT OK: 1 PDF pages" in mb(b, "init", "input/scan.pdf")


def test_damaged_pdf_is_a_message_not_a_traceback(workspace):
    (workspace / "input" / "book.pdf").write_bytes(b"%PDF-1.4\nthis is not a pdf\n")
    out = mb(workspace, "init", expect=1)
    assert "cannot open" in out and "Traceback" not in out


# ---------- documents through pandoc ----------

DOC = """---
title: The Doc
---

# Chapter One

Some *emphasis* and **bold** text with a note.[^a] And a [link](https://example.com).

![A blue box](pic.png)

```
code line 1

code line 3
```

1. First step.

   More about the first step.

2. Second step.

| Card | Count |
|------|-------|
| Ace  | 4     |

> A quote that runs on.

##### Deep heading

## Second Section

Closing words.

[^a]: The note text.
"""

# measured by a round trip: pandoc writes the fixture in the format, then the adapter reads it back
CARRIES = {
    "markdown": {"note", "code", "continuation", "quote"},
    "html": {"note", "code", "continuation", "quote"},
    "epub": {"note", "code", "continuation", "quote"},
    "docx": {"note", "code", "quote"},
    "odt": {"note", "continuation", "quote"},
    "rtf": set(),
}
SUFFIX = {"markdown": "md", "html": "html", "epub": "epub", "docx": "docx", "odt": "odt", "rtf": "rtf"}


def pandoc(*args, cwd):
    import pypandoc
    subprocess.run([pypandoc.get_pandoc_path(), *args], cwd=str(cwd), check=True, capture_output=True)


@pytest.mark.parametrize("kind", list(CARRIES))
def test_document_becomes_done_pages(tmp_path, kind):
    from PIL import Image
    ws = make_workspace(tmp_path / "w")
    inp = ws / "input"
    Image.new("RGB", (60, 40), (30, 90, 160)).save(inp / "pic.png")
    (inp / "src.md").write_text(DOC, encoding="utf-8")
    name = f"doc.{SUFFIX[kind]}"
    if kind == "markdown":
        (inp / name).write_text(DOC, encoding="utf-8")
    else:
        pandoc("src.md", "-s", "-o", name, cwd=inp)
    (inp / "src.md").unlink()
    profile(ws, source=f"input/{name}")
    out = mb(ws, "init")
    assert f"INIT OK: {kind} {name}" in out and "Traceback" not in out
    plist = json.loads((ws / "state" / "pages.json").read_text())
    assert all(p["paged"] is False and p["src"] is None for p in plist)
    md = "\n\n".join((ws / "work" / "en" / f"{p['id']}.md").read_text() for p in plist)
    assert all((ws / "work" / "en" / f"{p['id']}.ok").exists() for p in plist)
    assert re.search(r"^# Chapter One$", md, re.M) and "*emphasis*" in md and "**bold**" in md
    assert "[link](https://example.com)" in md
    figs = re.findall(r"^\[\[FIG file=(\S+) \| n=- \| cap=(.*)\]\]$", md, re.M)
    assert len(figs) == 1 and (ws / "figures" / figs[0][0]).exists() and not figs[0][0].startswith("p0")
    assert re.search(r"^[|+].*Ace", md, re.M), "the table survives as a pipe or grid table"
    assert "Deep heading" in md and "##### Deep" not in md
    has = {"note": bool(re.search(r"^\[\^\w+\]: The note text\.$", md, re.M)),
           "code": "```\ncode line 1\n\ncode line 3\n```" in md,
           "continuation": bool(re.search(r"^1\.\s+First step\.\n\n\s+More about the first step\.", md, re.M)),
           "quote": bool(re.search(r"^> A quote", md, re.M))}
    for k in CARRIES[kind]:
        assert has[k], f"{kind} lost {k}"
    if kind in ("markdown", "html", "epub"):
        assert figs[0][1] == "A blue box"
    if has["continuation"]:
        mb(ws, "merge")
        seg = "\n".join(f.read_text() for f in sorted((ws / "src" / "en").glob("u*.md")))
        assert re.search(r"-->\n1\.\s+First step\.\n\n\s+More about", seg), "a list item stays one segment"


def test_plain_text_paragraphs_verse_and_escapes(tmp_path):
    ws = make_workspace(tmp_path / "w")
    wrapped = "This line is wrapped by the author's editor at a fixed width and\ncontinues on the next line of the file to\nfinish the sentence that *stays literal*."
    verse = "Roses red,\nviolets blue,\ncards in hand."
    (ws / "input" / "notes.txt").write_text(wrapped + "\n\n" + verse + "\n\n# not a heading\n", encoding="utf-8")
    out = mb(ws, "init", "input/notes.txt")
    assert "INIT OK: text notes.txt -> 1 pages" in out
    md = (ws / "work" / "en" / "p0001.md").read_text()
    assert "fixed width and continues on the next line of the file to finish" in md
    assert r"\*stays literal\*" in md
    assert "Roses red,\\\nviolets blue," in md
    assert "\n\\# not a heading" in md


def test_html_tab_title_is_not_a_heading_when_the_body_has_one(workspace):
    (workspace / "input" / "page.html").write_text(
        "<html><head><title>Tab Name</title></head><body><h1>Real Title</h1><p>Body text.</p></body></html>", encoding="utf-8")
    mb(workspace, "init", "input/page.html")
    md = (workspace / "work" / "en" / "p0001.md").read_text()
    assert "# Real Title" in md and "Tab Name" not in md


def test_unreadable_document_is_a_message_not_a_traceback(workspace):
    (workspace / "input" / "bad.docx").write_bytes(b"PK\x03\x04 not really a zip")
    out = mb(workspace, "init", "input/bad.docx", expect=1)
    assert "ERROR: pandoc could not read bad.docx as docx" in out and "Traceback" not in out


def test_missing_source_is_a_message(workspace):
    out = mb(workspace, "init", expect=1)
    assert "input/book.pdf not found" in out or "book.pdf not found" in out
    out = mb(workspace, "init", "input/nothing.epub", expect=1)
    assert "nothing.epub not found" in out and "Traceback" not in out


# ---------- a folder of Markdown files ----------

def docs(root):
    (root / "guide").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / ".git" / "HEAD.md").write_text("# not docs\n")
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "node_modules" / "pkg" / "README.md").write_text("# a dependency\n")
    (root / "index.md").write_text(
        "---\ntitle: Home\ndescription: >\n  First line.\n\n  Second paragraph.\n---\n\n# Welcome\n\n"
        "Intro with a note.[^1]\n\n    indented code\n\n    more code\n\n[^1]: The note.\n", encoding="utf-8")
    (root / "guide" / "setup.md").write_text(
        "# Setup\n\n1. Install.\n\n   ```bash\n   mb init\n\n   mb status\n   ```\n\n2. Done.\n\n![diagram](img/d.png)\n",
        encoding="utf-8")
    (root / "guide" / "big.md").write_text("# Big\n\n" + "\n\n".join(f"## Part {i}\n\n" + text(4) for i in range(12)),
                                           encoding="utf-8")
    (root / "guide" / "d.png").write_bytes(b"\x89PNG")


def test_tree_pages_follow_files_and_units_cut_at_files(tmp_path):
    ws = make_workspace(tmp_path / "w", source="input/docs", content="docs")
    docs(ws / "input" / "docs")
    with open(ws / "profile.yaml", "a", encoding="utf-8") as f:
        f.write("page_max_words: 400\n")
    out = mb(ws, "init")
    assert "INIT OK: tree docs/ -> 3 Markdown files" in out
    plist = json.loads((ws / "state" / "pages.json").read_text())
    files = [p["file"] for p in plist]
    assert files == sorted(files) and "HEAD.md" not in " ".join(files) and "node_modules" not in " ".join(files)
    assert files.count("guide/big.md") > 1 and files.count("index.md") == 1
    first = (ws / "work" / "en" / f"{plist[files.index('index.md')]['id']}.md").read_text()
    assert "\n---\ntitle: Home\ndescription: >\n  First line.\n\n  Second paragraph.\n---\n\n# Welcome" in first
    assert "```\nindented code\n\nmore code\n```" in first
    setup = (ws / "work" / "en" / f"{plist[files.index('guide/setup.md')]['id']}.md").read_text()
    assert "1. Install.\n\n   ```bash\n   mb init\n\n   mb status\n   ```" in setup and "![diagram](img/d.png)" in setup
    out = mb(ws, "merge")
    us = json.loads((ws / "state" / "units.json").read_text())
    pf = {p["id"]: p["file"] for p in plist}
    for u in us:
        assert pf[u["pages"][0]] == pf[u["pages"][1]] == u["file"]
    assert [u["file"] for u in us if u["file"] != "guide/big.md"] == ["guide/setup.md", "index.md"]
    home = next(u for u in us if u["file"] == "index.md")
    seg = (ws / "src" / "en" / f"{home['id']}.md").read_text()
    assert seg.startswith(f"<!-- s:{home['id']}.001 -->\n---\ntitle: Home") and "Second paragraph.\n---\n\n<!-- s:" in seg
    again = mb(ws, "init")
    assert "already read" in again


def test_a_new_page_range_needs_force_and_sets_old_transcriptions_aside(workspace):
    from PIL import Image, ImageDraw
    ims = []
    for k in range(3):
        im = Image.new("RGB", (600, 800), "white")
        ImageDraw.Draw(im).rectangle([100, 100 + 150 * k, 500, 200 + 150 * k], outline="black", width=8)
        ims.append(im)
    ims[0].save(workspace / "input" / "book.pdf", save_all=True, append_images=ims[1:], resolution=100.0)
    profile(workspace, detector="cv", ocr_engine="none")
    mb(workspace, "init", "--pages=2-3")
    trx = workspace / "work" / "en"
    (trx / "p0001.md").write_text("<!-- page p0001 | printed 2 | starts_mid no | ends_mid no -->\nThe second page.\n")
    mb(workspace, "check-page", "p0001")
    assert mb(workspace, "init", "--pages=2-3").count("INIT OK") == 1 and (trx / "p0001.ok").exists()
    out = mb(workspace, "init", expect=1)
    assert "holds PDF pages (2 pages, 2-3)" in out and "asks for others (3 pages, 1-3)" in out and "--force" in out
    assert (trx / "p0001.ok").exists()
    out = mb(workspace, "init", "--force")
    assert "INIT OK: 3 PDF pages -> 3 pages" in out and "page files whose page changed went to" in out
    assert [p["src"] for p in json.loads((workspace / "state" / "pages.json").read_text())] == [1, 2, 3]
    assert not (trx / "p0001.md").exists() and not (trx / "p0001.ok").exists()
    (moved,) = (trx / "stale").glob("*/p0001.md")
    assert "The second page." in moved.read_text()
    assert mb(workspace, "next", "transcribe") == "p0001 p0002 p0003"
