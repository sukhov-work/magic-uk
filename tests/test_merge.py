"""merge: steps laid out across facing pages, the step-order report, joins at page breaks only for
paginated pages, and units that follow the files of a docs tree."""
import json, re
from conftest import make_workspace, mb

HEAD = "<!-- page {p} | printed {n} | starts_mid {s} | ends_mid {e} -->\n"


def pages(ws, bodies, paged=True, files=None, flags=None):
    """Write page files, state/pages.json, and mark the pages done through check-page."""
    d = ws / "work" / "en"
    d.mkdir(parents=True, exist_ok=True)
    plist = []
    for k, body in enumerate(bodies, 1):
        p = f"p{k:04d}"
        s, e = (flags or {}).get(p, ("no", "no"))
        (d / f"{p}.md").write_text(HEAD.format(p=p, n=k, s=s, e=e) + body + "\n", encoding="utf-8")
        x = {"id": p, "src": k if paged else None, "paged": paged}
        if files:
            x["file"] = files[k - 1]
        plist.append(x)
    (ws / "state").mkdir(exist_ok=True)
    (ws / "state" / "pages.json").write_text(json.dumps(plist), encoding="utf-8")
    mb(ws, "check-page", *[x["id"] for x in plist])


def steps(ws):
    text = "\n".join((ws / "src" / "en" / f"u{i:03d}.md").read_text(encoding="utf-8")
                     for i in range(1, 1 + len(json.loads((ws / "state" / "units.json").read_text()))))
    return [int(n) for n in re.findall(r"^\*\*(\d+)\.\*\*", text, re.M)]


def spread(left, right):
    return ["## The Spread\n\nYou need a deck.\n\n" + "\n\n".join(f"**{n}.** Step {n} of the routine." for n in left),
            "\n\n".join(f"**{n}.** Step {n} of the routine." for n in right) + "\n\nThat is all."]


def test_facing_pages_steps_are_interleaved(workspace):
    pages(workspace, spread([1, 3, 5], [2, 4, 6]))
    out = mb(workspace, "merge")
    assert steps(workspace) == [1, 2, 3, 4, 5, 6]
    assert "1 facing-page spreads interleaved, 0 breaks" in out
    assert (workspace / "work" / "step_order.txt").read_text() == ""


def test_interleave_keeps_figures_with_their_steps_and_the_text_around(workspace):
    figs = workspace / "figures"
    figs.mkdir()
    for n in (1, 4):
        (figs / f"s{n}.png").write_bytes(b"\x89PNG")
    left = ["## The Spread", "You need a deck.", "**1.** Step one.", "[[FIG file=s1.png | n=1 | cap=One]]",
            "**3.** Step three.", "**5.** Step five.", "Closing words on the left."]
    right = ["Before the steps on the right.", "**2.** Step two.", "**4.** Step four.",
             "[[FIG file=s4.png | n=4 | cap=Four]]", "**6.** Step six.", "That is all."]
    pages(workspace, ["\n\n".join(left), "\n\n".join(right)])
    mb(workspace, "merge")
    segs = re.findall(r"<!-- s:\S+ -->\n(.*?)(?=\n\n<!-- s:|\n*\Z)", (workspace / "src" / "en" / "u001.md").read_text(), re.S)
    assert segs == ["## The Spread", "You need a deck.", "Before the steps on the right.", "**1.** Step one.",
                    "[[FIG file=s1.png | n=1 | cap=One]]", "**2.** Step two.", "**3.** Step three.", "**4.** Step four.",
                    "[[FIG file=s4.png | n=4 | cap=Four]]", "**5.** Step five.", "**6.** Step six.",
                    "Closing words on the left.", "That is all."]


def test_spread_mode_off_keeps_page_order(tmp_path):
    ws = make_workspace(tmp_path / "w")
    with open(ws / "profile.yaml", "a", encoding="utf-8") as f:
        f.write("layout:\n  steps_across_spread: off\n")
    pages(ws, spread([1, 3, 5], [2, 4, 6]))
    out = mb(ws, "merge")
    assert steps(ws) == [1, 3, 5, 2, 4, 6]
    assert "0 facing-page spreads interleaved" in out
    assert "p0002: 5 -> 2" in (ws / "work" / "step_order.txt").read_text()


def test_spread_mode_on_takes_a_spread_auto_does_not(tmp_path):
    auto = make_workspace(tmp_path / "a")
    pages(auto, spread([2, 4], [1, 3]))
    mb(auto, "merge")
    assert steps(auto) == [2, 4, 1, 3]
    on = make_workspace(tmp_path / "b")
    with open(on / "profile.yaml", "a", encoding="utf-8") as f:
        f.write("layout:\n  steps_across_spread: on\n")
    pages(on, spread([2, 4], [1, 3]))
    mb(on, "merge")
    assert steps(on) == [1, 2, 3, 4]


def test_other_step_notation_near_a_page_break_is_listed(workspace):
    pages(workspace, ["## Routine\n\nIntro.\n\n1. Hold the deck.\n\n2. Cut it.",
                      "(3) Turn the top card.\n\nAfterword text here.\n\nMore text.\n\nEnd.\n\n7) Far from any break."])
    mb(workspace, "merge")
    rep = (workspace / "work" / "step_order.txt").read_text()
    assert "step 2 in another notation" in rep and "step 3 in another notation" in rep
    assert "step 7" not in rep


def test_paragraph_joins_across_a_printed_page_break(workspace):
    pages(workspace, ["The spectator takes the card and", "puts it back in the deck."],
          flags={"p0001": ("no", "yes"), "p0002": ("yes", "no")})
    out = mb(workspace, "merge")
    assert "MERGE OK: 1 blocks" in out
    assert "card and puts it back" in (workspace / "src" / "en" / "u001.md").read_text()


def test_born_digital_pages_never_join_or_interleave(workspace):
    body = spread([1, 3, 5], [2, 4, 6])
    pages(workspace, [body[0] + "\n\nThe spectator takes the card and", "puts it back.\n\n" + body[1]],
          paged=False, flags={"p0001": ("no", "yes"), "p0002": ("yes", "no")})
    out = mb(workspace, "merge")
    assert "0 facing-page spreads interleaved" in out
    assert steps(workspace) == [1, 3, 5, 2, 4, 6]
    assert "card and puts it back" not in (workspace / "src" / "en" / "u001.md").read_text()


def test_units_follow_the_files_of_a_tree(workspace):
    pages(workspace, ["---\ntitle: A\n---\n\n# A\n\nFirst file text.", "# B\n\nSecond file text with[^1] a note.\n\n[^1]: Note.",
                      "More of the second file."], paged=False, files=["a.md", "b.md", "b.md"])
    mb(workspace, "merge")
    us = json.loads((workspace / "state" / "units.json").read_text())
    assert [u["file"] for u in us] == ["a.md", "b.md"]
    assert us[1]["pages"] == ["p0002", "p0003"]
    first = (workspace / "src" / "en" / "u001.md").read_text()
    assert first.startswith("<!-- s:u001.001 -->\n---\ntitle: A\n---\n\n<!-- s:u001.002 -->\n# A")
    second = (workspace / "src" / "en" / "u002.md").read_text()
    assert "[^1]" in second and "[^p0002-1]" not in second


def test_a_remerge_sets_aside_translations_whose_source_changed(workspace):
    pages(workspace, [f"# {t}\n\nThe {t.lower()} part of the routine." for t in ("One", "Two", "Three", "Four")])
    mb(workspace, "merge")
    out = workspace / "out" / "uk"
    out.mkdir(parents=True, exist_ok=True)
    for k, t in enumerate(("Перший", "Другий", "Третій", "Четвертий"), 1):
        (out / f"u{k:03d}.md").write_text(f"<!-- s:u{k:03d}.001 -->\n# {t}\n\n<!-- s:u{k:03d}.002 -->\n{t} розділ трюку.\n",
                                          encoding="utf-8")
    mb(workspace, "check-unit", "u001", "u002", "u003", "u004")
    keep = (out / "u001.ok").read_text()
    (workspace / "state" / "outline_fix.tsv").write_text("p0003\t1\t0\n", encoding="utf-8")
    res = mb(workspace, "merge")
    assert re.search(r"moved 3 translations whose source changed or is gone to \S*out/uk/stale/\S+: u002 u003 u004", res)
    assert (out / "u001.md").exists() and (out / "u001.ok").read_text() == keep
    assert not any((out / f"u00{k}.md").exists() for k in (2, 3, 4))
    (box,) = (out / "stale").iterdir()
    assert "Четвертий" in (box / "u004.md").read_text(encoding="utf-8") and (box / "u003.ok").exists()
    assert "Four" in (workspace / "src" / "en" / "u003.md").read_text(encoding="utf-8")
    assert mb(workspace, "next", "translate") == "u002 u003"
    assert "moved" not in mb(workspace, "merge")
