"""Word matching for any language pair through ./mb: spellings of a term, a non-Latin source,
the three fallbacks for target word forms, and term candidates in another source language."""
from conftest import make_workspace, mb
from test_checks import GLOSSARY, codes, write_units


def test_hyphenated_spaced_and_joined_spellings(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="de")
    write_units(ws, {"u001": [
        ("Keep the card in finger-palm.", "Halten Sie die Karte im Finger-Palm."),
        ("Keep the card in fingerpalm.", "Halten Sie die Karte im Finger Palm."),
        ("Keep the card in finger palm.", "Halten Sie die Karte im Fingerpalm."),
        ("Push the card into an out jog.", "Schieben Sie die Karte in den Outjog."),
        ("Push the card into an out-jog.", "Schieben Sie die Karte zurück."),
        ("Keep the card in finger palm.", "Halten Sie die Karte fest."),
    ]}, glossary=GLOSSARY + "finger palm,Fingerpalm,,,n,Y,high,\noutjog,Outjog,,,n,Y,high,\n")
    found = codes(mb(ws, "check-unit", "u001"))
    assert found == {("WARN", "TERM_MISSING", "u001.005"), ("WARN", "TERM_MISSING", "u001.006")}


def test_split_needs_a_real_part_of_the_term(workspace):
    ws = workspace
    write_units(ws, {"u001": [
        ("The spectator says yes.", "Глядач каже «так»."),
        ("The spectator says yes.", "Глядачка каже «так»."),
        ("Make a nick in the card.", "Зробіть надріз над річкою."),
        ("Make a nick in the card.", "Зробіть мітку над річкою."),
    ]}, glossary=GLOSSARY + "spectator,глядачка,,,n,Y,high,\nnick,надріз,,,n,Y,high,\n")
    found = codes(mb(ws, "check-unit", "u001"))
    assert found == {("WARN", "TERM_MISSING", "u001.001"), ("WARN", "TERM_MISSING", "u001.004")}


def test_cyrillic_source_to_latin_target(tmp_path):
    ws = make_workspace(tmp_path / "w", source_lang="uk", target_lang="en")
    write_units(ws, {"u001": [
        ("Тримайте колоду в лівій руці (рис. 2).", "Hold the decks in your left hand (Fig. 2)."),
        ("Покладіть 3 карти на колоду.", "Put three cards on the pack ы."),
        ("Перетасуйте колоду, як на рис. 4.", "Shuffle the deck as shown."),
    ]}, glossary=GLOSSARY + "колода,deck,,pack,n,N,high,\n")
    found = codes(mb(ws, "check-unit", "u001", expect=1))
    assert found == {("ERROR", "FORBIDDEN_TERM", "u001.002"), ("WARN", "TERM_MISSING", "u001.002"),
                     ("WARN", "NUMBER", "u001.002"), ("ERROR", "FIGREF", "u001.003"), ("WARN", "NUMBER", "u001.003")}


def test_stem_matching_without_pack_or_lemmatizer(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="eu")
    write_units(ws, {"u001": [
        ("Take the deck.", "Hartu karta sortaren goiko karta."),
        ("Take the deck.", "Hartu kartak."),
    ]}, glossary=GLOSSARY + "deck,karta sorta,,,n,Y,high,\n")
    assert codes(mb(ws, "check-unit", "u001")) == {("WARN", "TERM_MISSING", "u001.002")}


def test_terms_follow_the_source_language(tmp_path):
    text = ("Der doppelte Abheber zeigt die falsche Karte. Danach folgt der doppelte Abheber noch einmal, "
            "und der Zuschauer sieht den doppelten Abheber nicht.\n\n")
    for lang, freq in (("de", True), ("eu", False)):
        ws = make_workspace(tmp_path / lang, source_lang=lang, target_lang="uk")
        (ws / "src" / lang).mkdir(parents=True)
        (ws / "src" / lang / "book.md").write_text(text * 3, encoding="utf-8")
        out = mb(ws, "terms")
        assert "TERMS:" in out and "English" not in out
        assert ("no word frequencies" not in out) == freq
        rows = (ws / "work" / "term_candidates.tsv").read_text(encoding="utf-8")
        assert "doppelte abheber" in rows.lower()
