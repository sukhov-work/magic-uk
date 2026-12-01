"""selftest: two legs with canned transcriptions and translations standing in for the workers.
The scan leg pushes a synthetic 3-page 'scanned' book (en -> uk, with packs) through every script:
rasterizer, OCR bridge, figure cropper, lemmatizer, pandoc, Typst, fonts. The text leg pushes a
born-digital Markdown file through init, merge, freeze, check and build in a language pair that
has no pack (en -> de). Proves the install in about a minute. The text is invented for the test."""
import json, os, pathlib, random, re, shutil, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parents[1]

PAGES = [
    {"h1": "CHAPTER ONE", "h2": "THE RISING GUEST", "cols": 1, "fig": (0.52, 0.30, 0.90, 0.56), "figcap": "Fig. 1. The left little finger holds a break above the chosen card.",
     "paras": [
        "This is the first trick I teach, because it rewards a light touch more than fast fingers. A spectator chooses a card, loses it in the deck, and watches it rise to the top three times.",
        "Hold the deck face down in the left hand. Lift about half the cards with the right hand and ask the spectator to replace the chosen card. As the halves come together, keep a break with the left little finger, as shown in Fig. 1.",
        "Now perform a double lift and show the wrong card. Say: \"Your card is shy. It only comes up when nobody is looking.\" Turn the two cards face down as one and deal the top card to the table.",
        "Snap your fingers and turn over the tabled card. It is the chosen card. Repeat the effect 2 more times, each time a little slower, and finish before the audience asks for a fourth."]},
    {"h2": "THE TRAVELLER'S STACK", "cols": 2, "fig": (0.30, 0.40, 0.70, 0.62), "figcap": "Fig. 2. The key card sits 12 cards from the top.",
     "paras": [
        "This routine needs a short setup. Before the audience arrives, arrange 12 cards on top of the deck and place a key card below them. A false shuffle keeps the stack in place.",
        "Give the deck one false cut and spread the cards face down across the table in a ribbon. Invite a spectator to touch any card in the upper third of the spread.",
        "Gather the spread, square up the deck and hold it in dealing position. Count aloud while you deal cards to the table until you reach the key card (Fig. 2). The next card is the one the spectator touched.",
        "Do not rush the count. The misdirection here is your voice, not your hands. Look at the spectator, not at the deck, and the method stays invisible."]},
    {"h2": "A NOTE ON PATTER", "cols": 1, "fig": None, "figcap": "",
     "paras": [
        "Patter is not decoration. It tells the audience where to look and when to relax. Write it down, read it aloud, and cut every sentence that you would not say to a friend.",
        "For the stack in the previous routine I use this order: AS, 10H, KD, 7C. Change it if you like, but keep the ace of spades on top, about 2 inches from your thumb.",
        "Practise in front of a mirror for 15 minutes a day. After a week the sleight of hand will feel like a habit and you can give your attention to the people in front of you."]},
]

UK = {
    "CHAPTER ONE": "РОЗДІЛ ПЕРШИЙ",
    "THE RISING GUEST": "ГІСТЬ, ЩО ПІДІЙМАЄТЬСЯ",
    "THE TRAVELLER'S STACK": "РОЗКЛАД МАНДРІВНИКА",
    "A NOTE ON PATTER": "КІЛЬКА СЛІВ ПРО ПРИМОВКИ",
    PAGES[0]["paras"][0]: "Цього фокуса я вчу найпершим, бо тут легка рука важить більше за швидкі пальці. Глядач вибирає карту, губить її в колоді й тричі бачить, як вона піднімається нагору.",
    PAGES[0]["paras"][1]: "Тримайте колоду сорочкою догори в лівій руці. Правою зніміть приблизно половину карт і попросіть глядача покласти вибрану карту назад. Коли половини зійдуться, утримуйте розрив (break) лівим мізинцем, як показано на рис. 1.",
    PAGES[0]["paras"][2]: "Тепер виконайте подвійний підйом і покажіть не ту карту. Скажіть: «Ваша карта сором'язлива. Вона виходить лише тоді, коли ніхто не дивиться». Переверніть дві карти сорочкою догори як одну й покладіть верхню карту на стіл.",
    PAGES[0]["paras"][3]: "Клацніть пальцями й переверніть карту на столі. Це вибрана карта. Повторіть ефект іще 2 рази, щоразу трохи повільніше, і зупиніться раніше, ніж публіка попросить четвертий.",
    PAGES[0]["figcap"]: "Рис. 1. Лівий мізинець утримує розрив над вибраною картою.",
    PAGES[1]["paras"][0]: "Цей номер потребує короткої підготовки. Поки публіка не зібралася, складіть 12 карт зверху колоди й покладіть під них ключову карту. Фальшиве тасування збереже розклад на місці.",
    PAGES[1]["paras"][1]: "Зробіть одне фальшиве зняття й розкладіть карти стрічкою на столі сорочкою догори. Запросіть глядача торкнутися будь-якої карти у верхній третині стрічки.",
    PAGES[1]["paras"][2]: "Зберіть стрічку, вирівняйте колоду й візьміть її в позицію для роздачі. Рахуйте вголос і роздавайте карти на стіл, доки не дійдете до ключової карти (рис. 2). Наступна карта і є та, якої торкнувся глядач.",
    PAGES[1]["paras"][3]: "Не кваптеся з рахунком. Відволікання уваги тут робить голос, а не руки. Дивіться на глядача, а не на колоду, і метод лишиться непомітним.",
    PAGES[1]["figcap"]: "Рис. 2. Ключова карта лежить на 12 карт нижче від верху.",
    PAGES[2]["paras"][0]: "Примовки не прикраса. Вони підказують публіці, куди дивитися й коли розслабитися. Запишіть їх, прочитайте вголос і викресліть кожне речення, якого не сказали б другові.",
    PAGES[2]["paras"][1]: "Для розкладу з попереднього номера я беру такий порядок: Т♠, 10♥, К♦, 7♣. Змініть його, якщо хочете, але піковий туз лишіть зверху, приблизно за 2 дюйми (5 см) від великого пальця.",
    PAGES[2]["paras"][2]: "Тренуйтеся перед дзеркалом по 15 хвилин на день. За тиждень спритність рук стане звичкою, і всю увагу можна буде віддати людям перед вами.",
}

GUIDE = """# Field Notes

## Getting started

Keep the notebook open on the left and the pencil on the right. Write 3 short lines before you begin, then read them aloud.

![A notebook with three short lines.](notebook.png)

- Date the page.
- Leave a margin of 2 centimetres.

```
mb status
```

## Next steps

Read the [guide](https://example.org/guide) once a week. After 4 weeks the notebook becomes a habit.
"""

DE = {
    "Field Notes": "Feldnotizen",
    "Getting started": "Erste Schritte",
    "Keep the notebook open on the left and the pencil on the right. Write 3 short lines before you begin, then read them aloud.":
        "Lassen Sie das Notizbuch links offen liegen und den Stift rechts. Schreiben Sie 3 kurze Zeilen, bevor Sie beginnen, und lesen Sie sie dann laut vor.",
    "A notebook with three short lines.": "Ein Notizbuch mit drei kurzen Zeilen.",
    "Date the page.": "Datieren Sie die Seite.",
    "Leave a margin of 2 centimetres.": "Lassen Sie einen Rand von 2 Zentimetern.",
    "Next steps": "Nächste Schritte",
    "Read the [guide](https://example.org/guide) once a week. After 4 weeks the notebook becomes a habit.":
        "Lesen Sie die [Anleitung](https://example.org/guide) einmal pro Woche. Nach 4 Wochen wird das Notizbuch zur Gewohnheit.",
}


def _font(size, bold=False):
    from PIL import ImageFont
    f = HERE / "fonts" / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
    return ImageFont.truetype(str(f), size) if f.exists() else ImageFont.load_default()


def _draw_page(spec, W=1650, H=2400):
    """Returns (PIL image, ocr_lines, figure box px or None)."""
    from PIL import Image, ImageDraw
    import numpy as np
    im = Image.new("L", (W, H), 244)
    d = ImageDraw.Draw(im)
    lines = []
    def put(x, y, text, font):
        d.text((x, y), text, fill=28, font=font)
        bb = d.textbbox((x, y), text, font=font)
        lines.append({"t": text, "c": 0.9, "b": [bb[0], bb[1], bb[2], bb[3]]})
        return bb[3] - bb[1]
    mx, y = 150, 150
    if spec.get("h1"):
        f = _font(54, True)
        put((W - d.textlength(spec["h1"], font=f)) / 2, y, spec["h1"], f)
        y += 130
    f = _font(42, True)
    put(mx, y, spec["h2"], f)
    y += 100
    fb = None
    if spec["fig"]:
        fx0, fy0, fx1, fy1 = spec["fig"]
        fb = [int(fx0 * W), int(fy0 * H), int(fx1 * W), int(fy1 * H)]
        x0, y0, x1, y1 = fb
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        d.ellipse([x0 + 20, cy - 60, x1 - 20, y1 - 10], outline=20, width=5)       # palm
        for k in range(4):                                                         # fingers
            xx = x0 + 70 + k * (x1 - x0 - 140) // 3
            d.line([(xx, cy - 40), (xx - 20 + 14 * k, y0 + 30)], fill=20, width=5)
        d.rounded_rectangle([cx - 150, cy - 30, cx + 150, cy + 130], radius=18, outline=20, width=5)  # deck
        d.line([(cx - 150, cy + 40), (cx + 150, cy + 52)], fill=20, width=3)
        lf = _font(30, True)
        d.text((cx - 190, cy + 20), "A", fill=20, font=lf)
        cf = _font(27)
        cap, cy2, cur = spec["figcap"].split(), y1 + 22, ""
        for w in cap + [None]:
            if w is None or d.textlength((cur + " " + w).strip(), font=cf) > (x1 - x0):
                put(x0, cy2, cur, cf)
                cy2 += 40
                cur = w or ""
            else:
                cur = (cur + " " + w).strip()
        cap_bottom = cy2
    bf = _font(31)
    lh = 46
    cols = spec["cols"]
    gap = 70
    cw = (W - 2 * mx - gap * (cols - 1)) // cols
    words = []
    for p in spec["paras"]:
        words.append([w for w in p.split()])
    col, top = 0, y
    def span(yy):
        """x-range free of the figure on this text line, inside the current column."""
        a, b = mx + col * (cw + gap), mx + col * (cw + gap) + cw
        if fb and not (yy + lh < fb[1] - 25 or yy > cap_bottom + 15):
            if fb[0] - 30 <= a and fb[2] + 30 >= b:
                return None
            if a < fb[0] - 30 < b and (fb[0] - 30 - a) >= (b - fb[2] - 30):
                b = fb[0] - 30
            elif a < fb[2] + 30 < b:
                a = fb[2] + 30
            elif fb[0] - 30 <= a and fb[2] + 30 >= b:
                return None
        return (a, b) if b - a > 220 else None
    for pw in words:
        cur = ""
        i = 0
        while i <= len(pw):
            if y + lh > H - 170:
                col, y = col + 1, top
                if col >= cols:
                    break
            sp = span(y)
            if sp is None:
                y += lh
                continue
            w = pw[i] if i < len(pw) else None
            if w is None or d.textlength((cur + " " + w).strip(), font=bf) > sp[1] - sp[0]:
                if cur:
                    put(sp[0], y, cur, bf)
                    y += lh
                cur = ""
                if w is None:
                    break
                continue
            cur = (cur + " " + w).strip()
            i += 1
        y += 26
    put(W // 2 - 20, H - 110, str(random.randint(11, 99)), _font(26))  # page number (must be dropped)
    a = np.asarray(im).astype(np.float32)
    rng = np.random.default_rng(7)
    grad = np.linspace(0, -22, W)[None, :] + np.linspace(0, -10, H)[:, None]   # uneven lighting
    a = np.clip(a + grad + rng.normal(0, 7, a.shape), 0, 255).astype(np.uint8)
    return Image.fromarray(a), lines, fb


def _run(root, *args, expect=0):
    # ./mb next checks the prompts installed for Claude Code; the test works hold their own folder for them
    env = dict(os.environ, MB_WORK=str(root), PYTHONUNBUFFERED="1", MB_AGENTS_DIR=str(root / "work" / "agents"))
    r = subprocess.run([sys.executable, "-m", "mbk", *args], cwd=str(HERE), env=env, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    if (r.returncode != 0) != (expect != 0):
        print(f"--- ./mb {' '.join(args)} (exit {r.returncode}, expected {'non-zero' if expect else 0}) ---\n{out}")
        raise SystemExit(f"SELFTEST FAILED at: {' '.join(args)}\n  workdir kept: {root}")
    return out


def _scan_leg():
    from PIL import ImageFilter
    t0 = time.time()
    random.seed(3)
    root = pathlib.Path(tempfile.mkdtemp(prefix="mb_selftest_"))
    print("scan leg: a synthetic scanned book, en -> uk, language and domain packs")
    (root / "glossary").mkdir()
    shutil.copy(HERE / "packs" / "domain" / "card-magic" / "glossary.en-uk.csv", root / "glossary" / "glossary.csv")
    (root / "profile.yaml").write_text(
        'source_lang: en\ntarget_lang: uk\nlang_pack: uk\ndomain_packs: [card-magic]\n'
        'title: "Самоперевірка"\nauthor: "Тест"\ncolophon: "Переклад з англійської."\ncover_page: 1\nworkers: 2\n'
        'human_gates: []\n', encoding="utf-8")
    (root / "input").mkdir()
    imgs, truth = [], []
    for spec in PAGES:
        im, lines, fb = _draw_page(spec)
        truth.append((lines, fb))
        imgs.append(im.rotate(0.6, resample=3, fillcolor=236).filter(ImageFilter.GaussianBlur(0.8)).convert("RGB"))
    imgs[0].save(root / "input" / "book.pdf", save_all=True, append_images=imgs[1:], resolution=300.0)
    out = _run(root, "init")
    print(out.splitlines()[-1] if "INIT OK" not in out else [l for l in out.splitlines() if "INIT OK" in l][0])
    work = root / "work"
    real_ocr = any(json.loads(f.read_text())["lines"] for f in (work / "ocr").glob("p*.json")) if (work / "ocr").exists() else False
    if not real_ocr:  # not on macOS, or ocrmac failed: simulate the OCR second opinion
        for i, (lines, _) in enumerate(truth, 1):
            (work / "ocr" / f"p{i:04d}.json").write_text(json.dumps({"w": 1650, "h": 2400, "lines": lines}), encoding="utf-8")
            (work / "cand" / f"p{i:04d}.json").unlink(missing_ok=True)
        _run(root, "init")
    print(f"  OCR: {'Apple Vision (real)' if real_ocr else 'simulated (ocrmac not available here)'}")
    found = 0
    (work / "en").mkdir(exist_ok=True)
    for i, (spec, (lines, fb)) in enumerate(zip(PAGES, truth), 1):
        p = f"p{i:04d}"
        cands = json.loads((work / "cand" / f"{p}.json").read_text())
        ref = None
        if fb:
            for c in cands:
                b = c["b"]
                ix = max(0, min(b[2], fb[2]) - max(b[0], fb[0])) * max(0, min(b[3], fb[3]) - max(b[1], fb[1]))
                if ix / ((fb[2] - fb[0]) * (fb[3] - fb[1])) > 0.6 and ix / ((b[2] - b[0]) * (b[3] - b[1])) > 0.5:
                    ref = c["id"]
            found += ref is not None
            ref = ref or "box=" + ",".join(str(round(v)) for v in (fb[0] / 16.5, fb[1] / 24, fb[2] / 16.5, fb[3] / 24))
        body = ([f"# {spec['h1']}"] if spec.get("h1") else []) + [f"## {spec['h2']}"]
        for k, para in enumerate(spec["paras"]):
            body.append(para)
            if fb and k == 1:
                n = spec["figcap"].split(".")[1].strip()
                body.append(f"[[FIG {ref} | n={n} | cap={spec['figcap']}]]")
        (work / "en" / f"{p}.md").write_text(f"<!-- page {p} | printed {10 + i} | starts_mid no | ends_mid no -->\n" + "\n\n".join(body) + "\n", encoding="utf-8")
    nfig = sum(1 for s in PAGES if s["fig"])
    print(f"  figure detector found {found}/{nfig} drawings as candidates")
    out = _run(root, "check-page", "p0001", "p0002", "p0003")
    print("  " + " | ".join(l.strip() for l in out.splitlines() if l.startswith("ok")))
    bad = work / "en" / "p0003.md"
    keep = bad.read_text(encoding="utf-8")
    bad.write_text(keep.replace(PAGES[2]["paras"][2], ""), encoding="utf-8")
    out = _run(root, "check-page", "p0003")
    if "witness lines are not in your transcription" not in out:
        raise SystemExit(f"SELFTEST FAILED: omission was not detected\n{out}\n  workdir kept: {root}")
    bad.write_text(keep, encoding="utf-8")
    _run(root, "check-page", "p0003")
    print("  omission check: a dropped paragraph is detected")
    _run(root, "next", "transcribe", "--n", "2")
    _run(root, "outline")
    print("  " + _run(root, "merge").splitlines()[0])
    _run(root, "terms")
    (root / "state" / "brief.md").write_text("Selftest book. Register: friendly, direct.\n", encoding="utf-8")
    print("  " + _run(root, "freeze").splitlines()[-1])
    units = json.loads((root / "state" / "units.json").read_text())
    sys.path.insert(0, str(HERE))
    os.environ["MB_WORK"] = str(root)
    from mbk import common as C
    (root / "out" / "uk").mkdir(parents=True, exist_ok=True)
    for u in units:
        _run(root, "brief", u["id"])
        segs = C.segments(root / "src" / "en" / f"{u['id']}.md")
        outl = []
        for sid, s in segs.items():
            d = C.parse_fig(s)
            if d:
                t = f"[[FIG file={d['file']} | n={d['n']} | cap={UK[d['cap']]}]]"
            else:
                head = s[:len(s) - len(s.lstrip("# "))]
                t = head + UK[s.lstrip("# ").strip()] if head else UK[s]
            outl.append(f"<!-- s:{sid} -->\n{t}")
        (root / "out" / "uk" / f"{u['id']}.md").write_text("\n\n".join(outl) + "\n", encoding="utf-8")
    ids = [u["id"] for u in units]
    out = _run(root, "check-unit", *ids, "--edited")
    print("  " + " | ".join(l for l in out.splitlines() if l.startswith("ok")))
    last = root / "out" / "uk" / f"{ids[-1]}.md"
    keep = last.read_text(encoding="utf-8")
    last.write_text(keep.replace("15 хвилин", "кілька хвилин").replace("спритність рук", "ловкість рук").replace("Т♠", "туз"), encoding="utf-8")
    out = _run(root, "check-unit", ids[-1], expect=1)
    for code in ("NUMBER", "FORBIDDEN_TERM", "CARD"):
        if code not in out:
            raise SystemExit(f"SELFTEST FAILED: QA did not raise {code}\n{out}\n  workdir kept: {root}")
    last.write_text(keep, encoding="utf-8")
    _run(root, "check-unit", ids[-1], "--edited")
    print("  QA negatives: missing number, forbidden term and lost card notation are caught")
    _run(root, "check-all")
    out = _run(root, "build")
    print("  " + [l for l in out.splitlines() if l.startswith("VERIFY")][0])
    _run(root, "report")
    _run(root, "status")
    print(f"SELFTEST OK: scan leg in {time.time() - t0:.0f}s")
    return root


def _de(seg):
    """The canned German for one source block; code is kept as it is."""
    from mbk import common as C
    d = C.parse_fig(seg)
    if d:
        return f"[[FIG file={d.get('file', '')} | n={d.get('n', '-')} | cap={_de_line(d.get('cap', ''))}]]"
    if seg.startswith(("```", "~~~")):
        return seg
    out = []
    for line in seg.split("\n"):
        m = re.match(r"(#{1,6} |[-*+] |\d+[.)] |> )?(.*)$", line)
        out.append((m.group(1) or "") + _de_line(m.group(2)))
    return "\n".join(out)


def _de_line(s):
    if s.strip() not in DE:
        raise SystemExit(f"SELFTEST FAILED: the text leg has no canned translation for this block line: {s[:90]}")
    return DE[s.strip()]


def _text_leg():
    from PIL import Image, ImageDraw
    from mbk import common as C
    t0 = time.time()
    root = pathlib.Path(tempfile.mkdtemp(prefix="mb_selftest_text_"))
    print("text leg: a born-digital Markdown file, en -> de, no language pack")
    (root / "input").mkdir()
    (root / "input" / "guide.md").write_text(GUIDE, encoding="utf-8")
    im = Image.new("RGB", (480, 300), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([40, 30, 440, 270], outline="black", width=4)
    for k in range(3):
        d.line([(80, 90 + 60 * k), (400, 90 + 60 * k)], fill="black", width=3)
    im.save(root / "input" / "notebook.png")
    (root / "glossary").mkdir()
    (root / "glossary" / "glossary.csv").write_text(
        "source,target,alts,forbidden,pos,lock,conf,note\nnotebook,Notizbuch,,,noun,N,med,\n", encoding="utf-8")
    (root / "profile.yaml").write_text(
        'source_lang: en\ntarget_lang: de\nsource: input/guide.md\nsource_type: markdown\ncontent: document\n'
        'title: "Selbsttest"\nauthor: "Test"\nformats: [docx, html, md]\nworkers: 2\nhuman_gates: []\n', encoding="utf-8")
    out = _run(root, "init").splitlines()
    print("  " + next((l for l in out if "INIT OK" in l), out[-1]).strip())
    out = _run(root, "status")
    if "phase=merge" not in out:
        raise SystemExit(f"SELFTEST FAILED: a born-digital source should go straight to merge\n{out}\n  workdir kept: {root}")
    print("  status: no transcription phase for a source with reliable text")
    print("  " + _run(root, "merge").splitlines()[0])
    (root / "state" / "brief.md").write_text("Selftest guide. Register: plain, polite (Sie).\n", encoding="utf-8")
    print("  " + _run(root, "freeze").splitlines()[-1])
    units = json.loads((root / "state" / "units.json").read_text())
    (root / "out" / "de").mkdir(parents=True, exist_ok=True)
    for u in units:
        segs = C.segments(root / "src" / "en" / f"{u['id']}.md")
        (root / "out" / "de" / f"{u['id']}.md").write_text(
            "\n\n".join(f"<!-- s:{sid} -->\n{_de(s)}" for sid, s in segs.items()) + "\n", encoding="utf-8")
    ids = [u["id"] for u in units]
    out = _run(root, "check-unit", *ids, "--edited", "--reviewed")
    print("  " + " | ".join(l for l in out.splitlines() if l.startswith("ok")))
    _run(root, "check-all")
    out = _run(root, "build")
    print("  " + [l for l in out.splitlines() if l.startswith("VERIFY")][0])
    _run(root, "report")
    out = _run(root, "status")
    if "phase=done" not in out:
        raise SystemExit(f"SELFTEST FAILED: status should say phase=done after the build\n{out}\n  workdir kept: {root}")
    print(f"SELFTEST OK: text leg in {time.time() - t0:.0f}s")
    return root


def main(argv):
    t0 = time.time()
    roots = [_scan_leg()]
    try:
        roots.append(_text_leg())
    finally:
        for r in roots if "--keep" not in argv else []:
            shutil.rmtree(r, ignore_errors=True)
    print(f"SELFTEST OK in {time.time() - t0:.0f}s" + (f" (workdirs: {' '.join(map(str, roots))})" if "--keep" in argv else ""))
