"""check-unit and check-all through ./mb: the check registry, protected content, number
words, waivers and the broken-check report."""
import json
from conftest import make_workspace, mb

GLOSSARY = "source,target,alts,forbidden,pos,lock,conf,note\n"


def write_units(ws, units, glossary=None, waivers=None):
    """units: unit id -> list of (source, target) segments. Writes units.json, both unit files and the glossary."""
    import yaml
    prof = yaml.safe_load((ws / "profile.yaml").read_text(encoding="utf-8"))
    src, out, state = ws / "src" / prof["source_lang"], ws / "out" / prof["target_lang"], ws / "state"
    for d in (src, out, state):
        d.mkdir(parents=True, exist_ok=True)
    for uid, segs in units.items():
        for d, k in ((src, 0), (out, 1)):
            body = "\n\n".join(f"<!-- s:{uid}.{i:03d} -->\n{seg[k]}" for i, seg in enumerate(segs, 1))
            (d / f"{uid}.md").write_text(body + "\n", encoding="utf-8")
    meta = [{"id": u, "title": f"Chapter > {u}", "pages": ["p0001", "p0001"], "words": 10, "figs": 0} for u in units]
    (state / "units.json").write_text(json.dumps(meta), encoding="utf-8")
    if glossary is not None:
        (ws / "glossary" / "glossary.csv").write_text(glossary, encoding="utf-8")
    for uid, lines in (waivers or {}).items():
        (out / f"{uid}.waive").write_text("".join(f"{c}\t{s}\tfalse alarm\n" for c, s in lines), encoding="utf-8")
    return ws


def codes(out):
    """(severity, code, segment) of every issue line of check-unit."""
    return {tuple(line.split()[:3]) for line in out.splitlines() if line.startswith(("ERROR", "WARN"))}


def test_ukrainian_pack_and_card_domain(tmp_path):
    ws = make_workspace(tmp_path / "w", lang_pack="uk", domain_packs=["card-magic"])
    write_units(ws, {"u001": [
        ("The order is AS, 10H, KD, 7C.", "Порядок: Т♠, 10♥, К♦."),
        ("Take the ♠ and ♥ cards.", "Візьміть карти ♠."),
        ("Hold the deck and wait.", "Тримайте колоду й чекайте ёж."),
        ('Say "go" - and wait.', 'Скажіть "іди" - і чекайте.'),
        ("Ask Smith to wait.", "Попросіть Smith зачекати."),
        ("Ask Vernon to wait.", "Попросіть Vernon зачекати."),
    ]})
    (ws / "glossary" / "dnt.txt").write_text("Vernon\n", encoding="utf-8")
    found = codes(mb(ws, "check-unit", "u001", expect=1))
    assert ("WARN", "LATIN", "u001.005") in found and not any(s == "u001.006" for _, _, s in found)
    assert ("ERROR", "CARD", "u001.001") in found
    assert not any(c == "NUMBER" and s == "u001.001" for _, c, s in found)
    assert ("ERROR", "SUIT", "u001.002") in found
    assert ("ERROR", "RUSSIAN_LETTER", "u001.003") in found
    assert {("WARN", "QUOTES", "u001.004"), ("WARN", "DASH", "u001.004")} <= found


def test_target_without_pack(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="de")
    write_units(ws, {"u001": [
        ("Shuffle the deck and deal 12 cards.", "Das Kartenspiel wird gemischt, dann werden 12 Karten verteilt."),
        ('Say "now" - and the card is gone.', 'Sagen Sie "jetzt" - und die Karte ist weg.'),
        ("Turn the deck over and shuffle it again slowly.", "Drehen Sie es um und warten Sie einen Moment."),
        ("Deal 15 cards.", "Verteilen Sie fünfzehn Karten."),
    ]}, glossary="en,de,alts,forbidden,pos,lock,conf,note\nshuffle,mischen,,,v,Y,high,\ndeck,Kartenspiel,,,n,Y,high,\n")
    found = codes(mb(ws, "check-unit", "u001", expect=1))
    assert found == {("WARN", "TERM_MISSING", "u001.003"), ("ERROR", "NUMBER", "u001.004")}


def test_number_words(tmp_path):
    ws = make_workspace(tmp_path / "w", lang_pack="uk", number_words={3: ["три"], 12: "дванадцять"})
    write_units(ws, {"u001": [
        ("Deal 3 cards to the table.", "Покладіть на стіл трьох карт."),
        ("Give 12 cards to the spectator.", "Дайте глядачеві дванадцять карт."),
        ("Count 12 cards aloud.", "Порахуйте вголос усі карти."),
    ]})
    found = codes(mb(ws, "check-unit", "u001", expect=1))
    assert found == {("ERROR", "NUMBER", "u001.003")}


def test_protected_content(workspace):
    ws = workspace
    fm_src = "---\ntitle: Getting started\nslug: getting-started\nsidebar_label: Start\n---"
    fm_ok = "---\ntitle: Початок роботи\nslug: getting-started\nsidebar_label: Початок\n---"
    fm_bad = "---\ntitle: Початок роботи\nslug: pochatok\n---"
    code = "```bash\ngit push origin main --force-with-lease\n```"
    write_units(ws, {"u001": [
        (fm_src, fm_ok),
        (code, code),
        ("Run `mb check` and open https://example.com/docs/start.", "Запустіть `mb check` і відкрийте https://example.com/docs/start."),
        ("Hello, {name}! You have %s new {{ count }} messages.", "Привіт, {name}! У вас %s нових {{ count }} повідомлень."),
    ], "u002": [
        (fm_src, fm_bad),
        (code, "```bash\ngit push origin main\n```"),
        ("Run `mb check` now.", "Запустіть `mb перевірка` зараз."),
        ("Hello, {name}! You have %s messages.", "Привіт, {імʼя}! У вас %d повідомлень."),
    ]})
    out = mb(ws, "check-unit", "u001")
    assert "ok u001" in out and not codes(out)
    found = codes(mb(ws, "check-unit", "u002", expect=1))
    assert ("ERROR", "FRONT_MATTER", "u002.001") in found
    assert {("ERROR", "PROTECTED", f"u002.{i:03d}") for i in (2, 3, 4)} <= found
    assert not any(c in ("UNTRANSLATED", "LATIN") for _, c, _ in found)


def test_broken_check(workspace):
    ws = workspace
    write_units(ws, {
        "u001": [("Deal 15 cards.", "Роздайте карти.")],
        "u002": [("Deal 16 cards.", "Роздайте карти.")],
        "u003": [("Deal 17 cards.", "Роздайте карти."), ("Wait 18 seconds.", "Зачекайте.")],
    }, waivers={"u001": [("NUMBER", "u001.001")], "u002": [("NUMBER", "*")], "u003": [("NUMBER", "u003.001")]})
    out = mb(ws, "check-all", expect=1)
    assert "BROKEN CHECK NUMBER: waived in 3 of 3 units" in out
    summary = json.loads((ws / "build" / "qa_summary.json").read_text(encoding="utf-8"))
    assert summary["broken_checks"] == ["NUMBER"] and summary["units_with_errors"] == ["u003"]


def test_one_waiver_in_a_small_work_is_not_broken(workspace):
    ws = workspace
    write_units(ws, {"u001": [("Deal 15 cards.", "Роздайте карти.")]}, waivers={"u001": [("NUMBER", "u001.001")]})
    out = mb(ws, "check-all")
    assert "BROKEN CHECK" not in out
    assert json.loads((ws / "build" / "qa_summary.json").read_text(encoding="utf-8"))["broken_checks"] == []


def test_waived_in_a_third_is_not_broken(workspace):
    ws = workspace
    write_units(ws, {
        "u001": [("Deal 15 cards.", "Роздайте карти.")],
        "u002": [("Deal 16 cards.", "Роздайте 16 карт.")],
        "u003": [("Deal 17 cards.", "Роздайте 17 карт.")],
    }, waivers={"u001": [("NUMBER", "u001.001")], "u002": [("NUMBER", "*")]})
    out = mb(ws, "check-all")
    assert "BROKEN CHECK" not in out
    assert json.loads((ws / "build" / "qa_summary.json").read_text(encoding="utf-8"))["broken_checks"] == []


def test_a_waiver_never_silences_structure(workspace):
    ws = workspace
    write_units(ws, {"u001": [("Deal the cards.", "Роздайте карти."), ("Wait.", "Зачекайте.")]},
                waivers={"u001": [("SEG_IDS", "u001"), ("SEG_IDS", "*"), ("EMPTY", "*")]})
    f = ws / "out" / "uk" / "u001.md"
    f.write_text("<!-- s:u001.001 -->\nРоздайте карти.\n", encoding="utf-8")
    out = mb(ws, "check-unit", "u001", expect=1)
    assert ("ERROR", "SEG_IDS", "u001") in codes(out) and "FAILED u001" in out
    assert "waiver for EMPTY, SEG_IDS is not honoured" in out
    f.write_text("<!-- s:u001.001 -->\nРоздайте карти.\n\n<!-- s:u001.002 -->\n\n", encoding="utf-8")
    assert ("ERROR", "EMPTY", "u001.002") in codes(mb(ws, "check-unit", "u001", expect=1))
    assert "BROKEN CHECK" not in mb(ws, "check-all", expect=1)


def test_a_repeated_segment_id_fails(workspace):
    ws = workspace
    write_units(ws, {"u001": [("Deal the cards.", "Роздайте карти."), ("Wait.", "Зачекайте.")]})
    f = ws / "out" / "uk" / "u001.md"
    f.write_text("<!-- s:u001.001 -->\nРоздайте карти.\n\n<!-- s:u001.002 -->\nЗачекайте.\n\n"
                 "<!-- s:u001.002 -->\nЗачекайте ще.\n", encoding="utf-8")
    out = mb(ws, "check-unit", "u001", expect=1)
    assert ("ERROR", "SEG_IDS", "u001") in codes(out) and "repeated=['u001.002']" in out


def test_numbers_are_whole_tokens(workspace):
    ws = workspace
    write_units(ws, {"u001": [
        ("Deal 15 cards.", "Роздайте 150 карт."),
        ("Take 1.5 decks.", "Візьміть 1,5 колоди."),
        ("Count 12 cards, then the 17th.", "Перелічіть 12 карт, а тоді 17-ту."),
    ]})
    assert codes(mb(ws, "check-unit", "u001", expect=1)) == {("ERROR", "NUMBER", "u001.001")}


def claims(ws):
    d = ws / "work" / "claims"
    return sorted(f.name for f in d.iterdir()) if d.exists() else []


def test_a_pass_ends_only_the_claim_of_its_stage(workspace):
    ws = workspace
    write_units(ws, {"u001": [("Wait.", "Зачекайте.")]})
    d = ws / "work" / "claims"
    d.mkdir(parents=True)
    for ph in ("translate", "edit", "review"):
        (d / f"u001.{ph}").write_text(json.dumps({"t": 0, "state": []}))
    mb(ws, "check-unit", "--all")
    assert claims(ws) == ["u001.edit", "u001.review", "u001.translate"]
    mb(ws, "check-unit", "u001", "--edited")
    assert claims(ws) == ["u001.review", "u001.translate"]
    mb(ws, "check-unit", "u001")
    assert claims(ws) == ["u001.review"]
    mb(ws, "check-unit", "u001", "--reviewed")
    assert claims(ws) == []


def test_ids_past_999_units(workspace):
    ws = workspace
    write_units(ws, {"u999": [("Wait.", "Зачекайте.")], "u1001": [("Deal 15 cards.", "Роздайте 15 карт.")]})
    assert "ok u1001" in mb(ws, "check-unit", "u1001")
    out = mb(ws, "brief", "u1001")
    assert "===== UNIT u1001 |" in out and "TEXT JUST BEFORE THIS UNIT" in out and "Зачекайте." in out


TITLE = "source,target,alts,forbidden,pos,lock,conf,note\nThe Rising Guest,Гість що підіймається,,,title,Y,high,\n" \
        "rising card,карта що підіймається,,,noun,N,med,\n"


def test_a_title_row_with_capitals_matches_as_written(workspace):
    ws = workspace
    write_units(ws, {"u001": [("Read The Rising Guest first.", "Спершу прочитайте розділ."),
                              ("The guest is rising: the rising guest.", "Гість підводиться."),
                              ("A Rising Card is shown.", "Показують карту.")]}, glossary=TITLE)
    found = codes(mb(ws, "check-unit", "u001"))
    assert ("WARN", "TERM_MISSING", "u001.001") in found and ("WARN", "TERM_MISSING", "u001.003") in found
    assert not any(s == "u001.002" for _, _, s in found)


def test_freeze_warns_when_the_title_has_no_row(tmp_path):
    ws = make_workspace(tmp_path / "w", title="Гість")
    write_units(ws, {"u001": [("Wait.", "Зачекайте.")]}, glossary=GLOSSARY + "rising card,карта,,,noun,N,med,\n")
    out = mb(ws, "freeze")
    assert "WARN: profile.yaml sets the title «Гість», and the glossary has no pos=title row" in out
    assert out.splitlines()[-1].startswith("GLOSSARY FROZEN")
    (ws / "glossary" / "glossary.csv").write_text(TITLE, encoding="utf-8")
    assert "WARN" not in mb(ws, "freeze")
    assert "WARN" not in mb(make_workspace(tmp_path / "x"), "freeze")
