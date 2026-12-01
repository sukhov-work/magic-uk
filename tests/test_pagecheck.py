"""check-page: the mask= option of a figure line, pages from born-digital sources, and the block model."""
import json, os, pathlib, sys, tempfile
os.environ["MB_WORK"] = tempfile.mkdtemp(prefix="mb_pure_")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import cv2
import numpy as np
from conftest import mb
from mbk.pagecheck import btype, split_blocks

HEAD = "<!-- page {p} | printed 1 | starts_mid no | ends_mid no -->\n"


def page(ws, p, body):
    d = ws / "work" / "en"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{p}.md").write_text(HEAD.format(p=p) + body + "\n", encoding="utf-8")


def framed_block(ws, p):
    """A page image with a drawn frame (the figure) and a solid block of 'body text' inside it."""
    img = np.full((1000, 800, 3), 240, np.uint8)
    cv2.rectangle(img, (200, 300), (600, 700), (20, 20, 20), 8)
    cv2.rectangle(img, (340, 440), (460, 560), (20, 20, 20), -1)
    d = ws / "work" / "clean"
    d.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(d / f"{p}.jpg"), img)


def centre(f):
    im = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
    h, w = im.shape
    return float(im[int(h * 0.42):int(h * 0.58), int(w * 0.42):int(w * 0.58)].mean())


def test_mask_whitens_text_inside_a_figure(workspace):
    for p in ("p0001", "p0002"):
        framed_block(workspace, p)
    fig = "[[FIG box=20,25,80,75 | n=1 | cap=Fig. 1."
    page(workspace, "p0001", fig + " | mask=40,42,60,58]]")
    page(workspace, "p0002", fig + "]]")
    out = mb(workspace, "check-page", "p0001", "p0002")
    assert "ok    p0001" in out and "ok    p0002" in out
    masked, plain = centre(workspace / "figures" / "p0001_f1.jpg"), centre(workspace / "figures" / "p0002_f1.jpg")
    assert plain < 80, "control: without a mask the block inside the frame stays dark"
    assert masked > 200, "mask= must paint the rectangle with the paper colour"


def test_bad_mask_is_an_error(workspace):
    framed_block(workspace, "p0001")
    page(workspace, "p0001", "[[FIG box=20,25,80,75 | n=1 | cap=x | mask=60,42,40,58]]")
    out = mb(workspace, "check-page", "p0001", expect=1)
    assert "bad mask" in out


def test_born_digital_figure_needs_its_file_and_no_image(workspace):
    page(workspace, "p0001", "# Title\n\nSome text.\n\n[[FIG file=img-1.png | n=- | cap=A box]]")
    out = mb(workspace, "check-page", "p0001", expect=1)
    assert "figure file 'img-1.png'" in out and "Traceback" not in out
    (workspace / "figures").mkdir(exist_ok=True)
    cv2.imwrite(str(workspace / "figures" / "img-1.png"), np.zeros((10, 10, 3), np.uint8))
    out = mb(workspace, "check-page", "p0001")
    assert "ok    p0001: words=" in out and "figs=1" in out
    assert "no witness" in out
    assert (workspace / "figures" / "img-1.png").exists(), "check-page must not delete adapter figures"


def test_crop_ref_without_page_image_is_a_clear_error(workspace):
    page(workspace, "p0001", "Text.\n\n[[FIG c1 | n=1 | cap=x]]")
    out = mb(workspace, "check-page", "p0001", expect=1)
    assert "no page image" in out and "Traceback" not in out


def test_witness_words_are_not_only_ascii(workspace):
    framed_block(workspace, "p0001")
    lines = [{"t": f"Тримайте колоду сорочкою догори в лівій руці, рядок {i}", "c": 0.9,
              "b": [100, 40 + i * 20, 700, 55 + i * 20]} for i in range(8)]
    d = workspace / "work" / "ocr"
    d.mkdir(parents=True)
    (d / "p0001.json").write_text(json.dumps({"w": 800, "h": 1000, "lines": lines}), encoding="utf-8")
    page(workspace, "p0001", "\n\n".join(l["t"] for l in lines))
    out = mb(workspace, "check-page", "p0001")
    assert "recall=1.0" in out


def test_split_blocks_keeps_fences_front_matter_and_continuations():
    text = ("---\ntitle: Home\ndescription: >\n  one\n\n  two\n---\n\n# Head\n\n"
            "```\ncode 1\n\ncode 3\n```\n\n1. Step.\n\n   More on the step.\n\n2. Next.\n\n"
            "[^1]: A note.\n\n    Its second paragraph.\n\nPlain.")
    b = split_blocks(text)
    assert [btype(x) for x in b] == ["front", "h1", "code", "list", "list", "note", "p"]
    assert b[0].startswith("---\n") and b[0].endswith("\n---")
    assert "\n\ncode 3" in b[2]
    assert b[3].endswith("   More on the step.")


def test_indented_code_becomes_one_fenced_block_when_asked():
    text = "Para.\n\n    x = 1\n\n    y = 2\n\nAfter."
    assert split_blocks(text) == ["Para.", "x = 1", "y = 2", "After."]
    b = split_blocks(text, code=True)
    assert b == ["Para.", "```\nx = 1\n\ny = 2\n```", "After."]


def test_a_rule_on_a_scanned_page_is_not_front_matter():
    b = split_blocks("---\n\nThe trick begins.\n\n---\n\nIt ends.")
    assert b == ["---", "The trick begins.", "---", "It ends."]
    assert btype("+-----+-----+\n| a   | b   |\n+-----+-----+") == "table"


def test_a_flagged_figure_keeps_its_crop_and_the_report_lists_it(workspace):
    framed_block(workspace, "p0001")
    page(workspace, "p0001", "Text.\n\n[[FIG box=20,25,80,75 | n=1 | cap=Fig. 1. | flag=cut at the page edge]]")
    (workspace / "state").mkdir()
    (workspace / "state" / "pages.json").write_text(json.dumps([{"id": "p0001"}]))
    out = mb(workspace, "check-page", "p0001")
    assert "ok    p0001" in out and "flagged=1" in out
    assert (workspace / "figures" / "p0001_f1.jpg").exists()
    ok = json.loads((workspace / "work" / "en" / "p0001.ok").read_text())
    assert ok["flags"] == ["p0001_f1.jpg: cut at the page edge"] and ok["nfig"] == 1
    mb(workspace, "report")
    rep = (workspace / "build" / "REPORT.md").read_text(encoding="utf-8")
    part = rep.split("### Pages a transcriber marked for their figures", 1)[1].split("###", 1)[0]
    assert part.strip() == "- p0001: p0001_f1.jpg: cut at the page edge"
