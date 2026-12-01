"""probe: type, size, layout and language of a source, a plan and a time estimate, without a model."""
import json, os, pathlib, sys, tempfile
os.environ["MB_WORK"] = tempfile.mkdtemp(prefix="mb_pure_")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from conftest import make_workspace, mb
from test_adapters import docs, scan_pdf, text_pdf


def lines(out):
    return {l.split(":", 1)[0]: l for l in out.splitlines() if l.startswith("PROBE")}


def test_probe_text_pdf_in_a_work(workspace):
    text_pdf(workspace / "input")
    with open(workspace / "profile.yaml", "a", encoding="utf-8") as f:
        f.write("source: input/book.pdf\n")
    out = mb(workspace, "probe")
    L = lines(out)
    assert "(text-pdf, 8 pages" in L["PROBE source"]
    assert "8 of 8 pages" in L["PROBE text layer"]
    assert "6 of 8 sampled pages need a worker" in L["PROBE layout"]
    assert L["PROBE language"].startswith("PROBE language: en ")
    assert "PROBE recommend: source_type=text-pdf transcribe=auto view_mode=" in out
    R = json.loads((workspace / "state" / "probe.json").read_text())
    assert R["type"] == "text-pdf" and R["to_transcribe"] == 6 and R["packets"] >= 1
    assert pathlib.Path(R["sheet"]).exists() and R["sheet"].startswith(str(workspace / "work" / "contact"))
    assert set(R["minutes"]) == {"transcribe", "translate", "edit", "review", "merge_glossary_build", "total"}


def test_probe_without_a_work_only_prints(tmp_path):
    empty = tmp_path / "nowork"
    empty.mkdir()
    src = tmp_path / "src"
    src.mkdir()
    pdf = text_pdf(src)
    out = mb(empty, "probe", str(pdf))
    assert "PROBE source:" in out and "PROBE wrote" not in out
    assert "PROBE sheet: none without a work" in out
    assert list(empty.iterdir()) == []
    out = mb(empty, "probe", expect=1)
    assert "usage: ./mb probe PATH" in out


def test_probe_scan_without_ocr_warns(tmp_path):
    ws = make_workspace(tmp_path / "w", ocr_engine="none")
    scan_pdf(ws / "input" / "book.pdf")
    out = mb(ws, "probe")
    L = lines(out)
    assert "(scan-pdf, 1 pages" in L["PROBE source"]
    assert "OCR confidence n/a" in L["PROBE scan"]
    assert "no OCR on the sample" in out
    assert "transcribe=auto view_mode=" in L["PROBE recommend"] and "pages_per_batch=" in L["PROBE recommend"]


def test_probe_tree_and_language_mismatch(tmp_path):
    ws = make_workspace(tmp_path / "w", source_lang="de", source="input/docs", content="docs")
    docs(ws / "input" / "docs")
    out = mb(ws, "probe")
    L = lines(out)
    assert "(tree, 3 pages, 3 files" in L["PROBE source"]
    assert "the text looks like en, the profile says source_lang de" in out
    assert "PROBE recommend: source_type=tree content=docs transcribe=auto view_mode=full pages_per_batch=5" in out
    assert "PROBE content=docs: each Markdown file is translated and written back" in out
    assert json.loads((ws / "state" / "probe.json").read_text())["recommend"]["content"] == "docs"


def test_probe_damaged_pdf_is_a_warning(tmp_path):
    ws = make_workspace(tmp_path / "w", source_type="scan-pdf")
    (ws / "input" / "book.pdf").write_bytes(b"%PDF-1.4\nnot a pdf at all\n")
    out = mb(ws, "probe")
    assert "PROBE warn: cannot open the PDF" in out and "Traceback" not in out


def test_language_guess():
    from mbk.probe import guess_lang
    assert guess_lang("The spectator takes a card and puts it back into the middle of the deck, and you find it.")[0] == "en"
    assert guess_lang("Der Zuschauer zieht eine Karte und steckt sie in die Mitte des Spiels zurück, und Sie finden sie wieder.")[0] == "de"
    assert guess_lang("Глядач бере карту й кладе її назад у середину колоди, а ви знаходите її знову за мить.")[0] == "uk"
    assert guess_lang("Зритель берёт карту и кладёт её обратно в середину колоды, а вы находите её снова.")[0] == "ru"
    assert guess_lang("12 34 56")[0] == ""


def test_time_estimate_uses_the_measured_rates():
    from mbk.probe import plan
    R = {"type": "scan-pdf", "words": 34217, "to_transcribe": 228, "words_per_page": 150, "scan": {"columns": [1]}}
    plan(R, {"parallel": 8, "words_per_packet": 2600})
    m = R["minutes"]
    assert (m["transcribe"], m["translate"], m["edit"], m["review"]) == (62, 32, 20, 10)
    assert R["packets"] == 14
    plan(R, {"parallel": 4, "words_per_packet": 2600})
    assert R["minutes"]["translate"] == 64
