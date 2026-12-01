"""Workspace selection by MB_WORK and -w, the messages for a missing, broken or incomplete profile, the version, the
profile ./mb new writes and ./mb profile reads, and the glossary seeded from the domain packs. ./mb new runs with
MB_WORKS in a throwaway folder."""
import csv, json, os, re, subprocess, sys
import yaml
from conftest import ENGINE, make_workspace, mb


def bare(*args, expect=0, **env):
    """./mb with no MB_WORK in the environment: the work comes from -w or from works/.current under MB_WORKS."""
    e = {k: v for k, v in os.environ.items() if k != "MB_WORK"}
    e.update(PYTHONUNBUFFERED="1", **env)
    r = subprocess.run([sys.executable, "-m", "mbk", *args], cwd=str(ENGINE), env=e, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    assert (r.returncode != 0) == (expect != 0), f"./mb {' '.join(args)} exited {r.returncode}\n{out}"
    assert "Traceback" not in out, out
    return out


def test_dash_w_selects_a_workspace_by_path(tmp_path, workspace):
    (workspace / "state").mkdir()
    (workspace / "state" / "pages.json").write_text(json.dumps([{"id": "p0001"}]))
    out = bare("-w", str(workspace), "status", MB_WORKS=str(tmp_path / "works"))
    assert "phase=transcribe" in out and "pages=0/1" in out


def test_dash_w_under_mb_work_names_the_same_work_or_is_refused(tmp_path, workspace):
    other = make_workspace(tmp_path / "other")
    out = mb(other, "-w", str(workspace), "status", expect=1)
    assert out.startswith("ERROR: -w ") and "names another work than MB_WORK" in out and len(out.splitlines()) == 1
    assert "phase=" in mb(workspace, "-w", str(workspace), "status")
    works = tmp_path / "works"
    make_workspace(works / "demo")
    assert "phase=" in mb(works / "demo", "-w", "demo", "status", env={"MB_WORKS": str(works)})
    assert "names another work" in mb(works / "demo", "-w", "other", "status", env={"MB_WORKS": str(works)}, expect=1)


def test_a_folder_without_a_profile_is_refused(tmp_path):
    (tmp_path / "bare").mkdir()
    out = mb(tmp_path / "bare", "status", expect=1)
    assert "has no profile.yaml" in out


def test_a_profile_needs_both_languages(tmp_path):
    ws = make_workspace(tmp_path / "w", target_lang="")
    out = mb(ws, "status", expect=1)
    assert "must set source_lang and target_lang" in out


def test_version_matches_the_package_metadata(tmp_path):
    want = re.search(r'^version = "([^"]+)"', (ENGINE / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
    assert mb(tmp_path / "none", "version") == f"mb {want}"


def test_help_lists_the_commands_of_a_release(workspace):
    out = mb(workspace, "help")
    for cmd in ("log --count NAME", "build [--allow-missing]", "verify", "report", "peek input|build", "selftest", "version"):
        assert cmd in out


def rows(f):
    with open(f, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def test_new_writes_a_short_commented_profile_and_seeds_the_glossary(tmp_path):
    works = tmp_path / "works"
    out = mb(tmp_path / "none", "new", "demo", "--source", "en", "--target", "uk", "--domain", "card-magic",
             env={"MB_WORKS": str(works)})
    ws = works / "demo"
    assert "NEW WORK demo" in out and (works / ".current").read_text().strip() == "demo"
    text = (ws / "profile.yaml").read_text(encoding="utf-8")
    p = yaml.safe_load(text)
    assert p["human_gates"] == ["strategy"] and p["domain_packs"] == ["card-magic"]
    for key in ("source_type", "content", "transcribe", "backend", "editor_pass", "accuracy_pass", "parallel",
                "budget_minutes", "human_gates"):
        line = next(l for l in text.splitlines() if l.startswith(key + ":"))
        assert "# " in line, key
    assert re.search(r"^# formats: ", text, re.M) and re.search(r"^# roles:", text, re.M)
    assert len(text.splitlines()) <= 30
    seed = rows(ENGINE / "packs" / "domain" / "card-magic" / "glossary.en-uk.csv")
    got = rows(ws / "glossary" / "glossary.csv")
    assert got[0][:2] == ["source", "target"] and got[1:] == seed[1:] and len(got) > 100
    assert "172 rows from packs/domain/card-magic/glossary.en-uk.csv" in out
    assert "already holds terms" in mb(ws, "seed", expect=1)
    (ws / "glossary" / "glossary.csv").write_text("source,target\nx,y\n", encoding="utf-8")
    assert "SEED" in mb(ws, "seed", "--force") and rows(ws / "glossary" / "glossary.csv")[1:] == seed[1:]
    assert "no domain pack zzz" in mb(tmp_path / "none", "new", "other", "--source", "en", "--target", "uk",
                                      "--domain", "zzz", env={"MB_WORKS": str(works)}, expect=1)
    assert not (works / "other").exists()


def test_seed_without_a_seed_for_the_pair_writes_the_header_row(tmp_path):
    works = tmp_path / "works"
    mb(tmp_path / "none", "new", "de", "--source", "en", "--target", "de", env={"MB_WORKS": str(works)})
    ws = works / "de"
    assert rows(ws / "glossary" / "glossary.csv") == [["source", "target", "alts", "forbidden", "pos", "lock", "conf", "note"]]
    make_workspace(ws, target_lang="de", domain_packs=["card-magic"])
    out = mb(ws, "seed")
    assert "header row only (no domain pack has a seed for en-de)" in out
    assert len(rows(ws / "glossary" / "glossary.csv")) == 1


def test_freeze_writes_an_empty_glossary_when_there_is_none(tmp_path):
    ws = make_workspace(tmp_path / "w")
    out = mb(ws, "freeze")
    assert "GLOSSARY FROZEN: 0 rows" in out
    assert (ws / "glossary" / "glossary.csv").read_text(encoding="utf-8") == "source,target,alts,forbidden,pos,lock,conf,note\n"
    lock = json.loads((ws / "state" / "glossary.lock").read_text())
    assert lock["rows"] == 0 and lock["sha"], "the lock names the file it froze"


def test_new_quotes_what_the_user_typed(tmp_path):
    works, src = tmp_path / "works", tmp_path / "from"
    src.mkdir()
    for name in ("Guide: part 1.md", "My Book #2.md"):
        (src / name).write_text("# Title\n\nOne sentence.\n", encoding="utf-8")
    for work, name in (("a", "Guide: part 1.md"), ("b", "My Book #2.md")):
        bare("new", work, "--from", str(src / name), "--source", "en", "--target", "no", "--domain", "card-magic",
             MB_WORKS=str(works))
        p = yaml.safe_load((works / work / "profile.yaml").read_text(encoding="utf-8"))
        assert (p["source"], p["target_lang"], p["domain_packs"]) == (f"input/{name}", "no", ["card-magic"])
        assert (works / work / "input" / name).exists()
        assert '"no"' in bare("profile", MB_WORKS=str(works))


def test_a_regional_target_seeds_from_the_base_language(tmp_path):
    works = tmp_path / "works"
    out = bare("new", "pt", "--source", "en", "--target", "uk-ua", "--domain", "card-magic", MB_WORKS=str(works))
    assert "172 rows from packs/domain/card-magic/glossary.en-uk.csv" in out


def test_a_broken_profile_ends_in_one_line_and_never_stops_new_use_works_or_doctor(tmp_path):
    works = tmp_path / "works"
    w = {"MB_WORKS": str(works)}
    bare("new", "good", "--source", "en", "--target", "uk", **w)
    bare("new", "bad", "--source", "en", "--target", "uk", **w)
    f = works / "bad" / "profile.yaml"
    for n, (text, says) in enumerate((('source_lang: "en"\ntarget_lang: "uk"\nsource: input/Guide: part 1.md\n',
                        "profile.yaml line 3 is not valid YAML (mapping values are not allowed here)"),
                       ("- en\n- uk\n", "profile.yaml must hold key: value lines; it holds a list"))):
        f.write_text(text, encoding="utf-8")
        for cmd in (("status",), ("profile",), ("agents", "--print", "translator")):
            out = bare(*cmd, expect=1, **w)
            assert out.startswith("ERROR: ") and says in out and len(out.splitlines()) == 1, out
        assert "* bad" in bare("works", **w) and bare("version", **w).startswith("mb ")
        assert "usage" in bare("help", **w)
        assert re.search(r"^invalid +profile +.*" + re.escape(says.split(" ", 1)[1]), bare("doctor", expect=1, **w), re.M)
        bare("new", f"third{n}", "--source", "en", "--target", "de", **w)
        assert bare("use", "bad", **w) == "USING bad"
    assert bare("use", "good", **w) == "USING good" and "phase=" in bare("status", **w)
    f.write_text('source_lang: "en"\ntarget_lang: "uk"\n', encoding="utf-8")
    bare("use", "bad", **w)
    assert "phase=" in bare("status", **w)


def test_profile_values_take_the_shape_of_their_default(tmp_path):
    ws = make_workspace(tmp_path / "w", formats="epub", domain_packs="card-magic", human_gates="pilot",
                        ocr_languages="de", parallel=None, budget_minutes="90", typography={"dash": "–"})
    out = mb(ws, "profile")
    for line in ('* formats              ["epub"]', '* domain_packs         ["card-magic"]', '* human_gates          ["pilot"]',
                 '* ocr_languages        ["de"]', "  parallel             8", "* budget_minutes       90.0",
                 '* typography           {"dash": "–"}', '  hard_stop            false'):
        assert line in out.splitlines(), line
    assert "phase=" in mb(ws, "status")
    works = tmp_path / "works"
    bare("new", "fresh", "--source", "en", "--target", "uk", MB_WORKS=str(works))
    out = bare("profile", MB_WORKS=str(works)).splitlines()
    for line in ('  accuracy_pass        "on"', '  editor_pass          "auto"', '  transcribe           "auto"'):
        assert line in out, "on and off read as YAML booleans keep their words"


def test_a_worker_cannot_select_create_or_install_works(tmp_path, workspace):
    works = tmp_path / "works"
    w = {"MB_WORKS": str(works), "MB_CWD": str(workspace)}
    for cmd in (("new", "x", "--source", "en", "--target", "uk"), ("use", "work"), ("agents",)):
        out = mb(workspace, *cmd, env=w, expect=1)
        assert out == f"ERROR: ./mb {cmd[0]} writes outside the workspace and is not for a worker (MB_CWD is set)"
    assert not works.exists() and not (tmp_path / "claude-agents").exists()
    assert "## Ukrainian" in mb(workspace, "agents", "--print", "translator", env=w)


def test_a_value_of_the_wrong_shape_names_the_key_the_value_and_what_is_allowed(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["pdf", "docxx"], domain_packs=["nosuch"], human_gates=["later"],
                        parallel="eight", timeout_minutes="soon", words_per_packet=2.5, layout="tight", formts=["pdf"])
    out = mb(ws, "profile", expect=1)
    want = ["formats: docxx not known; allowed: pdf, epub, fb2, docx, html, md",
            "domain_packs: nosuch not known; allowed: card-magic",
            "human_gates: later not known; allowed: strategy, pilot, glossary",
            'parallel: "eight" is not a number; allowed: a whole number',
            'timeout_minutes: "soon" is not a number; allowed: a number',
            "words_per_packet: 2.5 is not a number; allowed: a whole number",
            'layout: "tight" is not a map; allowed: key: value pairs, for example {key: value}']
    got = [l[len("ERROR: "):] for l in out.splitlines() if l.startswith("ERROR: ")]
    assert sorted(got) == sorted(want)
    assert '! parallel             "eight"' in out and '? formts               ["pdf"]' in out
    one = mb(ws, "status", expect=1)
    assert one == f"ERROR: {ws.resolve() / 'profile.yaml'}: {got[0]} (6 more: ./mb profile lists them)"
    doctor = mb(ws, "doctor", expect=1)
    assert all(f"invalid  profile                 {x}" in doctor for x in want)


def test_typography_merges_generic_then_the_pack_then_the_profile(tmp_path):
    code = "import json; from mbk import common as C; print(json.dumps(C.typography(), ensure_ascii=False))"
    got = {}
    for lang, extra in (("uk", {"quotes": ["„", "“"], "toc_title": "Inhalt"}), ("de", {}), ("uk", {})):
        ws = make_workspace(tmp_path / f"{lang}{len(extra)}", target_lang=lang, typography=extra)
        r = subprocess.run([sys.executable, "-c", code], cwd=str(ENGINE), capture_output=True, text=True,
                           env=dict(os.environ, MB_WORK=str(ws)))
        got[lang, bool(extra)] = json.loads(r.stdout)
    assert got["uk", True] == dict(got["uk", False], quotes=["„", "“"], toc_title="Inhalt")
    assert got["uk", False]["toc_title"] == "Зміст" and got["uk", False]["dash"] == "—"
    assert got["de", False]["toc_title"] == "" and got["de", False]["fonts"] == ["PT Serif", "DejaVu Sans"]


def test_new_copies_the_local_images_of_a_markdown_source(tmp_path):
    src = tmp_path / "doc"
    (src / "img" / "deep").mkdir(parents=True)
    from PIL import Image
    for k, f in enumerate(("img/a.png", "img/deep/b c.png", "img/c.jpg", "img/d.gif", "e.png", "../outside.png")):
        Image.new("RGB", (8, 8), (40 * k, 200 - 30 * k, 90)).save(src / f)
    (src / "Guide.md").write_text(
        "# Guide\n\n![a](img/a.png) and ![b](<img/deep/b c.png> \"title\")\n\n<img alt=\"c\" src=\"img/c.jpg\">\n\n"
        "![d][dee] ![e](img/deep/../../e.png?x=1#top) ![gone](img/missing.png) ![out](../outside.png)\n"
        "![web](https://example.org/x.png)\n\n[dee]: img/d.gif\n", encoding="utf-8")
    works = tmp_path / "works"
    out = bare("new", "doc", "--from", str(src / "Guide.md"), "--source", "en", "--target", "de", MB_WORKS=str(works))
    inp = works / "doc" / "input"
    assert sorted(str(p.relative_to(inp)) for p in inp.rglob("*") if p.is_file()) == \
        ["Guide.md", "e.png", "img/a.png", "img/c.jpg", "img/d.gif", "img/deep/b c.png"]
    assert "images: 5 copied into input/; not found: img/missing.png; outside the source folder, not copied: " \
           "../outside.png" in out
    bare("init", MB_WORKS=str(works))
    assert len(list((works / "doc" / "figures").glob("img-*"))) == 4, "each Markdown image reaches figures/"
    (src / "page.html").write_text('<html><body><h1>Page</h1><p><img alt="c" src="img/c.jpg"></p></body></html>',
                                   encoding="utf-8")
    out = bare("new", "page", "--from", str(src / "page.html"), "--source", "en", "--target", "de", MB_WORKS=str(works))
    assert "images: 1 copied into input/" in out
    bare("init", MB_WORKS=str(works))
    assert len(list((works / "page" / "figures").glob("img-*"))) == 1, "an HTML image reaches figures/"


def test_formats_the_profile_allows_are_the_ones_build_makes(tmp_path):
    code = "from mbk import build, common as C; print(sorted(C.FORMATS) == sorted(build.FILES))"
    r = subprocess.run([sys.executable, "-c", code], cwd=str(ENGINE), capture_output=True, text=True,
                       env=dict(os.environ, MB_WORK=str(make_workspace(tmp_path / "w"))))
    assert r.stdout.strip() == "True", r.stdout + r.stderr
