"""Build: formats from the profile, a template with no language of its own, a docs tree, each output read back,
and the two layout rules: a short step stays with its drawing, a heading keeps its stars on its line."""
import hashlib, json, re, time, zipfile
from conftest import make_workspace, mb

FILL = "Тримайте колоду в лівій руці, рахуйте карти вголос і дивіться на глядача, а не на руки. "


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()[:16]


def put_units(ws, units, tgt="uk"):
    """units: [(id, [blocks], extra unit keys)] -> target unit files with the marker of a passed check, a source file
    for each, and state/units.json."""
    meta = []
    for uid, blocks, extra in units:
        f, src = ws / "out" / tgt / f"{uid}.md", ws / "src" / "en" / f"{uid}.md"
        text = "\n\n".join(f"<!-- s:{uid}.{k:03d} -->\n{b}" for k, b in enumerate(blocks, 1)) + "\n"
        for x in (f, src):
            x.parent.mkdir(parents=True, exist_ok=True)
            x.write_text(text, encoding="utf-8")
        f.with_suffix(".ok").write_text(json.dumps({"sha": sha(f), "ssha": sha(src), "t": time.time()}))
        meta.append({"id": uid, "title": uid, "pages": ["p0001", "p0001"], "words": 50, "segs": len(blocks), "figs": 0, **extra})
    (ws / "state").mkdir(exist_ok=True)
    (ws / "state" / "units.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def figure(ws, name, size=(800, 1000)):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).rectangle([20, 20, size[0] - 20, size[1] - 20], outline="black", width=12)
    (ws / "figures").mkdir(exist_ok=True)
    im.save(ws / "figures" / name)


def pdf_pages(ws):
    """[(text, number of images)] per page of build/book.pdf."""
    import pypdfium2 as pdfium, pypdfium2.raw as raw
    d = pdfium.PdfDocument(str(ws / "build" / "book.pdf"))
    return [(d[i].get_textpage().get_text_range(), len(list(d[i].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]))))
            for i in range(len(d))]


def test_assembled_book_is_unchanged_for_the_uk_pack(tmp_path):
    ws = make_workspace(tmp_path / "w", lang_pack="uk", title='Книга "Тест"', author="")
    figure(ws, "p0001_f1.jpg")
    put_units(ws, [("u001", ["# РОЗДІЛ ★ ПЕРШИЙ ★★★", "## Трюк з колодою ★ ★", "Короткий крок перед малюнком.",
                             "[[FIG file=p0001_f1.jpg | n=1 | cap=Рис. 1. Карта ліва] видно]]",
                             "[[FIG file=p0002_f9.jpg | n=2 | cap=Немає файлу]]", "Текст ★ у абзаці лишається як є."], {}),
                   ("u002", [], {})])
    (ws / "out" / "uk" / "u002.md").unlink()
    (ws / "src" / "en" / "u002.md").write_text("<!-- s:u002.001 -->\n### Untranslated ★★\n\n<!-- s:u002.002 -->\nPlain paragraph.\n",
                                               encoding="utf-8")
    out = mb(ws, "build", "--allow-missing")
    assert "VERIFY OK" in out and "book.pdf" in out and "book.epub" in out and "book.fb2" in out
    assert "script Cyrl not checked: 1 units left in the source language" in out
    assert (ws / "build" / "book.md").read_text(encoding="utf-8") == (
        '---\ntitle: "Книга \\"Тест\\""\nlang: uk\n---\n\n'
        "# РОЗДІЛ ★ ПЕРШИЙ ★★★\n\n## Трюк з колодою ★ ★\n\nКороткий крок перед малюнком.\n\n"
        "![Рис. 1. Карта ліва\\] видно](figures/p0001_f1.jpg)\n\nТекст ★ у абзаці лишається як є.\n\n"
        "### Untranslated ★★\n\nPlain paragraph.\n")


def test_only_the_listed_formats_are_built_and_verified(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="de", formats=["docx", "html", "md"], title="Probe")
    figure(ws, "a.png", (300, 200))
    put_units(ws, [("u001", ["# Kapitel", "Ein kurzer Absatz.", "[[FIG file=a.png | n=1 | cap=Abb. 1. Ein Rahmen.]]"], {})], "de")
    out = mb(ws, "build")
    verify = next(l for l in out.splitlines() if l.startswith("VERIFY OK"))
    assert "book.docx (1 images" in verify and "book.html (1 images" in verify and "book.md (1 figures" in verify
    for f in ("book.docx", "book.html", "book.md"):
        assert (ws / "build" / f).exists()
    for f in ("book.pdf", "book.epub", "book.fb2", "book.typ"):
        assert not (ws / "build" / f).exists()
    assert 'lang="de"' in (ws / "build" / "book.html").read_text(encoding="utf-8")


def test_the_template_takes_language_fonts_and_figure_height_from_the_profile(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="pt-br", formats=["pdf"], figure_max_height_mm=50, title="Teste")
    put_units(ws, [("u001", ["# Capítulo", "Um parágrafo curto."], {})], "pt-br")
    mb(ws, "build")
    typ = (ws / "build" / "book.typ").read_text(encoding="utf-8")
    assert 'lang: "pt", region: "br"' in typ
    assert '#set text(font: ("PT Serif", "DejaVu Sans")' in typ
    assert "#outline(title: auto," in typ
    assert "let mh = 50mm" in typ
    assert not re.search(r"[А-Яа-яІіЇїЄєҐґ]", typ)


def test_figure_height_defaults_to_the_paper_size(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="de", formats=["pdf"], paper="a4")
    put_units(ws, [("u001", ["# Kapitel", "Ein Absatz."], {})], "de")
    mb(ws, "build")
    assert "let mh = 125mm" in (ws / "build" / "book.typ").read_text(encoding="utf-8")


def test_a_docs_tree_is_written_back_file_by_file(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="de", content="docs")
    figure(ws, "shot.png", (200, 120))
    code = "```bash\n./run --fast\n\n./run --check\n```"
    put_units(ws, [("u001", ["---\ntitle: Start\n---", "# Start", "Lies die [Anleitung](guide/setup.md)."], {"file": "index.md"}),
                   ("u002", ["# Einrichtung", code], {"file": "guide/setup.md"}),
                   ("u003", ["## Bild", "[[FIG file=shot.png | n=- | cap=Ein Bildschirm.]]"], {"file": "guide/setup.md"})], "de")
    out = mb(ws, "build")
    assert "BUILD OK: tree" in out and "VERIFY OK: build/tree (2 files" in out
    tree = ws / "build" / "tree"
    assert (tree / "index.md").read_text(encoding="utf-8") == \
        "---\ntitle: Start\n---\n\n# Start\n\nLies die [Anleitung](guide/setup.md).\n"
    assert (tree / "guide" / "setup.md").read_text(encoding="utf-8") == \
        f"# Einrichtung\n\n{code}\n\n## Bild\n\n![Ein Bildschirm.](../figures/shot.png)\n"
    assert (tree / "figures" / "shot.png").exists()
    assert not any((ws / "build" / f).exists() for f in ("book.pdf", "book.epub", "book.fb2"))


def test_status_reaches_done_for_a_docs_tree(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="de", content="docs", editor_pass="on")
    put_units(ws, [("u001", ["# Start", "Ein Absatz."], {"file": "index.md"})], "de")
    page = ws / "work" / "en" / "p0001.md"
    page.parent.mkdir(parents=True)
    page.write_text("<!-- page p0001 | printed - | starts_mid no | ends_mid no -->\n# Start\n\nA paragraph.\n", encoding="utf-8")
    (ws / "state" / "pages.json").write_text(json.dumps([{"id": "p0001", "file": "index.md"}]))
    src = ws / "src" / "en" / "u001.md"
    src.write_text("<!-- s:u001.001 -->\n# Start\n\n<!-- s:u001.002 -->\nA paragraph.\n", encoding="utf-8")
    out = ws / "out" / "de" / "u001.md"
    g = ws / "glossary" / "glossary.csv"
    g.write_text("source,target\n", encoding="utf-8")
    for f, d in ((page.with_suffix(".ok"), {"sha": sha(page)}), (out.with_suffix(".ok"), {"sha": sha(out), "ssha": sha(src)}),
                 (out.with_suffix(".edited"), {"sha": sha(out)}), (out.with_suffix(".reviewed"), {"sha": sha(out)}),
                 (ws / "state" / "glossary.lock", {"sha": sha(g)})):
        f.write_text(json.dumps({**d, "t": time.time()}))
    assert "phase=build" in mb(ws, "status")
    mb(ws, "build")
    assert "phase=done" in mb(ws, "status") and "built=yes" in mb(ws, "status")


def test_verify_fails_when_the_text_is_not_in_the_packs_script(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["html"])
    put_units(ws, [("u001", ["# Chapter", "This paragraph was never translated at all."], {})])
    out = mb(ws, "build", expect=1)
    assert "VERIFY FAIL" in out and "Cyrl" in out


def test_a_short_step_stays_on_the_page_of_its_drawing(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["pdf"], title="Липкі кроки")
    figure(ws, "f.png")
    blocks = ["# Кроки"]
    for i in range(18):
        blocks += [FILL * (i * 4 % 9 + 1), f"Крок {i:02d}: зніміть верхню карту.", "[[FIG file=f.png | n=- | cap=]]"]
    put_units(ws, [("u001", blocks, {})])
    mb(ws, "build")
    assert "#block(sticky: true)[Крок 00: зніміть верхню карту.]" in (ws / "build" / "book.typ").read_text(encoding="utf-8")
    pp = pdf_pages(ws)
    owner = [k for k, (_, n) in enumerate(pp) for _ in range(n)]
    for i in range(18):
        step = next(k for k, (t, _) in enumerate(pp) if f"Крок {i:02d}:" in t)
        assert step == owner[i], f"step {i:02d} is on page {step + 1}, its drawing on page {owner[i] + 1}"


def test_a_heading_keeps_its_stars_on_its_line(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["pdf"], title="Зірки")
    words = "Трюк з колодою для вечора серед друзів який варто показати після вечері коли всі сидять за столом".split()
    blocks = ["# Розділ"]
    for k in range(4, len(words) + 1):
        blocks += [f"## {' '.join(words[:k])} ★★★", "Короткий опис трюку."]
    put_units(ws, [("u001", blocks, {})])
    mb(ws, "build")
    lines = [l.strip() for t, _ in pdf_pages(ws) for l in t.splitlines()]
    assert sum("★★★" in l for l in lines) >= len(words) - 3
    alone = [l for l in lines if "★" in l and not re.search(r"\w", l.replace("★", ""))]
    assert not alone, f"stars on a line of their own: {alone}"


def test_epub_and_html_keep_a_paragraph_with_the_drawing_after_it(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["epub", "html"], title="Книга")
    figure(ws, "f.png", (300, 200))
    put_units(ws, [("u001", ["# Розділ", "Короткий крок.", "[[FIG file=f.png | n=1 | cap=Рис. 1. Рамка.]]"], {})])
    mb(ws, "build")
    rule = re.compile(r"figure\s*\{[^}]*break-before:\s*avoid")
    with zipfile.ZipFile(ws / "build" / "book.epub") as z:
        css = " ".join(z.read(n).decode() for n in z.namelist() if n.endswith(".css"))
        body = " ".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))
    html = (ws / "build" / "book.html").read_text(encoding="utf-8")
    assert rule.search(css) and rule.search(html)
    assert "p:has(+ figure)" in css and "p:has(+ figure)" in html
    assert re.search(r"<p>Короткий крок\.</p>\s*<figure", body) and re.search(r"<p>Короткий крок\.</p>\s*<figure", html)


def test_peek_says_when_the_source_has_no_pages(tmp_path):
    ws = make_workspace(tmp_path / "w", source="input/guide.md", source_type="markdown")
    (ws / "input" / "guide.md").write_text("# Guide\n\nText.\n", encoding="utf-8")
    assert "cannot be shown as pages" in mb(ws, "peek", "input")


def test_peek_shows_the_pages_of_a_pdf_source(tmp_path):
    from PIL import Image
    ws = make_workspace(tmp_path / "w", source="input/scan.pdf")
    ims = [Image.new("RGB", (600, 800), c) for c in ("white", "grey")]
    ims[0].save(ws / "input" / "scan.pdf", save_all=True, append_images=ims[1:])
    out = mb(ws, "peek", "input", "1-2")
    assert "LOOK" in out and (ws / "work" / "contact" / "peek_input_1-2.jpg").exists()


def test_a_caption_with_brackets_keeps_its_image_in_every_format(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["pdf", "epub", "fb2", "docx", "html", "md"], title="Дужки")
    figure(ws, "f.png", (300, 200))
    cap = "Рис. 3. Карта [word: guess] ліворуч"
    put_units(ws, [("u001", ["# Розділ", "Короткий абзац перед малюнком.", f"[[FIG file=f.png | n=3 | cap={cap}]]"], {})])
    out = mb(ws, "build")
    verify = next(l for l in out.splitlines() if l.startswith("VERIFY OK"))
    assert "book.epub (1 images" in verify and "book.fb2 (1 images" in verify and "book.docx (1 images" in verify
    assert "book.html (1 images" in verify and "book.md (1 figures" in verify
    md = (ws / "build" / "book.md").read_text(encoding="utf-8")
    assert "![Рис. 3. Карта \\[word: guess\\] ліворуч](figures/f.png)" in md
    assert sum(n for _, n in pdf_pages(ws)) == 1
    assert "[word: guess]" in " ".join(t for t, _ in pdf_pages(ws))


def test_a_docs_tree_carries_its_images_and_the_files_without_units(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="de", content="docs", source="input/docs")
    src = ws / "input" / "docs"
    for name, data in (("index.md", b"# Start\n"), ("empty.md", b""), ("config.json", b'{"x": 1}\n'),
                       ("guide/a.md", b"# A\n"), (".git/HEAD", b"ref\n"), ("notes.txt", b"plain\n")):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(data)
    for f in (src / "img" / "shot.png", src / ".vitepress" / "logo.png", ws / "input" / "shared" / "outside.png"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"\x89PNG fake " + f.name.encode())
    code = "```md\n![Beispiel](../shared/outside.png)\n```"
    put_units(ws, [("u001", ["# Start", "![Bild](img/shot.png)", "![Logo](.vitepress/logo.png)",
                             "![Außen](../shared/outside.png)", code], {"file": "index.md"}),
                   ("u002", ["# A", '<img src="../img/shot.png" alt="Bild">', "![Außen](../../shared/outside.png)",
                             "[Seite](../index.md)"], {"file": "guide/a.md"})], "de")
    out = mb(ws, "build")
    assert "BUILD OK: tree" in out and "VERIFY OK: build/tree (2 files" in out
    tree = ws / "build" / "tree"
    for name in ("empty.md", "config.json", "notes.txt", "img/shot.png", ".vitepress/logo.png"):
        assert (tree / name).read_bytes() == ((src / name).read_bytes()), name
    assert not (tree / ".git").exists()
    assert (tree / "figures" / "outside.png").read_bytes() == (ws / "input" / "shared" / "outside.png").read_bytes()
    index = (tree / "index.md").read_text(encoding="utf-8")
    assert "![Bild](img/shot.png)" in index and "![Außen](figures/outside.png)" in index and code in index
    a = (tree / "guide" / "a.md").read_text(encoding="utf-8")
    assert '<img src="../img/shot.png" alt="Bild">' in a and "![Außen](../figures/outside.png)" in a
    assert "[Seite](../index.md)" in a


def test_a_unit_counts_only_when_its_marker_says_it_is_translated(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["md"], title="Книга")
    put_units(ws, [("u001", ["# Книга", "Перший абзац."], {}), ("u002", ["Другий абзац."], {}), ("u003", ["Третій."], {})])
    half, src = ws / "out" / "uk" / "u002.md", ws / "src" / "en" / "u002.md"
    src.write_text("<!-- s:u002.001 -->\nThe second paragraph.\n", encoding="utf-8")
    half.with_suffix(".ok").write_text(json.dumps({"sha": sha(half), "ssha": sha(src)}))
    half.write_text(half.read_text(encoding="utf-8")[:20], encoding="utf-8")
    (ws / "src" / "en" / "u003.md").write_text("<!-- s:u003.001 -->\nThe third, changed.\n", encoding="utf-8")
    out = mb(ws, "build", expect=1)
    assert "2 units have no translation that passes check-unit: u002 u003" in out and "BUILD OK" not in out
    out = mb(ws, "build", "--allow-missing")
    assert "2 units left in the source language: u002 u003" in out and "VERIFY OK" in out
    md = (ws / "build" / "book.md").read_text(encoding="utf-8")
    assert "Перший абзац." in md and "The second paragraph." in md and "The third, changed." in md
    assert "Другий" not in md and "Третій" not in md


def test_one_title_in_two_forms_is_a_warning(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["md"], title="Книга про карти")
    put_units(ws, [("u001", ["# Книга карт", "Абзац."], {})])
    out = mb(ws, "build")
    assert "WARN: the work's one top-level heading «Книга карт» and the profile's title «Книга про карти» differ" in out
    put_units(ws, [("u001", ["# КНИГА ПРО КАРТИ", "Абзац."], {})])
    assert "top-level heading" not in mb(ws, "build")
    put_units(ws, [("u001", ["# Перший", "Абзац."], {}), ("u002", ["# Другий", "Абзац."], {})])
    assert "top-level heading" not in mb(ws, "build")


def docx_text(f):
    with zipfile.ZipFile(f) as z:
        return " ".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", z.read("word/document.xml").decode()))


def test_contents_title_follows_the_language(tmp_path):
    de = make_workspace(tmp_path / "de", target_lang="de", formats=["pdf", "epub", "docx", "html"], title="Probe")
    put_units(de, [("u001", ["# Kapitel", "Ein Absatz."], {}), ("u002", ["# Zweites", "Noch ein Absatz."], {})], "de")
    mb(de, "build")
    assert "#outline(title: auto," in (de / "build" / "book.typ").read_text(encoding="utf-8")
    pdf = " ".join(t for t, _ in pdf_pages(de))
    with zipfile.ZipFile(de / "build" / "book.epub") as z:
        nav = next(z.read(n).decode() for n in z.namelist() if n.endswith("nav.xhtml"))
    html = (de / "build" / "book.html").read_text(encoding="utf-8")
    for text in (pdf, re.search(r'<nav epub:type="toc".*?</nav>', nav, re.S).group(0), docx_text(de / "build" / "book.docx"),
                 re.search(r'<nav id="TOC".*?</nav>', html, re.S).group(0)):
        assert "Inhaltsverzeichnis" in text and "Contents" not in text
    uk = make_workspace(tmp_path / "uk", formats=["pdf", "epub"], lang_pack="uk", title="Книга")
    put_units(uk, [("u001", ["# Розділ", "Абзац."], {})])
    mb(uk, "build")
    assert "#outline(title: [Зміст]," in (uk / "build" / "book.typ").read_text(encoding="utf-8")
    assert "Зміст" in " ".join(t for t, _ in pdf_pages(uk))
    with zipfile.ZipFile(uk / "build" / "book.epub") as z:
        assert '<h1 id="toc-title">Зміст</h1>' in next(z.read(n).decode() for n in z.namelist() if n.endswith("nav.xhtml"))
