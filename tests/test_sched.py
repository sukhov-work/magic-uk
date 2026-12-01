"""Scheduler: claims between stages, counts held while a file is rewritten, batches by figure load,
status for every kind of work, the log and its counters, and a report that lists every flag."""
import hashlib, json, re, sys, time
import yaml
from conftest import ENGINE, make_workspace, mb


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()[:16]


def jdump(f, obj):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def pages(ws, n, done=True, cands=None):
    """n pages in state/pages.json; done ones get a page file and a matching marker."""
    jdump(ws / "state" / "pages.json", [{"id": f"p{i:04d}"} for i in range(1, n + 1)])
    if cands is not None:
        jdump(ws / "work" / "pages_stats.json", [{"id": f"p{i:04d}", "cands": c} for i, c in enumerate(cands, 1)])
    for i in range(1, n + 1):
        f = ws / "work" / "en" / f"p{i:04d}.md"
        if done:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f"<!-- page p{i:04d} | printed {i} | starts_mid no | ends_mid no -->\nText.\n", encoding="utf-8")
            jdump(f.with_suffix(".ok"), {"sha": sha(f), "t": time.time()})


def units(ws, n, translated=(), edited=(), reviewed=(), words=2000):
    """n units with source files; the listed ones get a target file and markers."""
    jdump(ws / "state" / "units.json", [{"id": f"u{i:03d}", "title": "T", "pages": ["p0001", "p0001"],
                                         "words": words, "segs": 1, "figs": 0} for i in range(1, n + 1)])
    for i in range(1, n + 1):
        uid = f"u{i:03d}"
        src = ws / "src" / "en" / f"{uid}.md"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(f"<!-- s:{uid}.001 -->\nSource text {i}.\n", encoding="utf-8")
        if uid in translated:
            out = ws / "out" / "uk" / f"{uid}.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(f"<!-- s:{uid}.001 -->\nТекст {i}.\n", encoding="utf-8")
            jdump(out.with_suffix(".ok"), {"sha": sha(out), "ssha": sha(src), "t": time.time()})
            for flag, ids in (("edited", edited), ("reviewed", reviewed)):
                if uid in ids:
                    jdump(out.with_suffix("." + flag), {"sha": sha(out)})


def frozen(ws):
    g = ws / "glossary" / "glossary.csv"
    g.write_text("source,target,alts,forbidden,pos,lock,conf,note\n", encoding="utf-8")
    jdump(ws / "state" / "glossary.lock", {"sha": sha(g), "t": time.time(), "rows": 0})


def claim(ws, name):
    f = ws / "work" / "claims" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"t": time.time(), "state": []}))


def rewrite(ws, uid):
    f = ws / "out" / "uk" / f"{uid}.md"
    f.write_text(f.read_text(encoding="utf-8") + "\n", encoding="utf-8")


def test_review_waits_for_a_live_edit_claim(workspace):
    make_workspace(workspace, editor_pass="off")
    ids = ("u001", "u002")
    units(workspace, 2, translated=ids)
    assert mb(workspace, "next", "edit", "--n", "1") == "u001"
    assert mb(workspace, "next", "review", "--n", "5") == "u002"


def test_edit_and_review_wait_for_a_live_translate_claim(workspace):
    make_workspace(workspace, editor_pass="off")
    units(workspace, 1, translated=("u001",))
    claim(workspace, "u001.translate")
    assert mb(workspace, "next", "edit") == "WAIT 1 items are still in flight"
    assert mb(workspace, "next", "review") == "WAIT 1 items are still in flight"


def test_translate_waits_while_an_editor_rewrites(workspace):
    units(workspace, 1, translated=("u001",))
    assert mb(workspace, "next", "edit") == "u001"
    rewrite(workspace, "u001")
    assert mb(workspace, "next", "translate") == "WAIT 1 items are still in flight"


def test_status_holds_a_unit_an_editor_rewrites(workspace):
    make_workspace(workspace, editor_pass="on")
    pages(workspace, 1)
    frozen(workspace)
    units(workspace, 2, translated=("u001", "u002"))
    assert mb(workspace, "next", "edit") == "u001"
    rewrite(workspace, "u001")
    out = mb(workspace, "status")
    assert "units=2/2" in out and "phase=edit" in out


def test_status_holds_a_unit_a_reviewer_rewrites(workspace):
    make_workspace(workspace, editor_pass="on")
    pages(workspace, 1)
    frozen(workspace)
    ids = ("u001", "u002")
    units(workspace, 2, translated=ids, edited=ids)
    assert mb(workspace, "next", "review") == "u001"
    rewrite(workspace, "u001")
    out = mb(workspace, "status")
    assert "units=2/2" in out and "edited=2/2" in out and "phase=review" in out


def test_transcription_batches_stop_at_the_figure_load(workspace):
    make_workspace(workspace, pages_per_batch=5, figs_per_batch=20)
    pages(workspace, 7, done=False, cands=[10, 10, 5, 0, 25, 1, 1])
    out = mb(workspace, "next", "transcribe", "--n", "10").splitlines()
    assert out == ["p0001 p0002", "p0003 p0004", "p0005", "p0006 p0007"]


def test_transcription_batches_stop_at_the_page_count(workspace):
    pages(workspace, 7, done=False, cands=[0] * 7)
    out = mb(workspace, "next", "transcribe", "--n", "10").splitlines()
    assert out == ["p0001 p0002 p0003 p0004 p0005", "p0006 p0007"]


def test_empty_workspace_points_to_probe_then_init(workspace):
    out = mb(workspace, "status")
    assert "phase=init" in out
    assert out.index("./mb probe") < out.index("./mb init")


def test_the_strategy_gate_holds_until_the_strategy_is_written(workspace):
    p = yaml.safe_load((workspace / "profile.yaml").read_text(encoding="utf-8"))
    del p["human_gates"]
    (workspace / "profile.yaml").write_text(yaml.safe_dump(p), encoding="utf-8")
    out = mb(workspace, "status")
    assert "phase=strategy" in out, "the gate is on by default"
    assert out.index("./mb probe") < out.index("state/strategy.md") < out.index("confirmation") < out.index("./mb init")
    pages(workspace, 1)
    out = mb(workspace, "status")
    assert "phase=strategy" in out and "human_gates: []" in out, "./mb init does not clear the gate"
    (workspace / "state" / "strategy.md").write_text("Born-digital text; no transcription.\n", encoding="utf-8")
    assert "phase=merge" in mb(workspace, "status")
    make_workspace(workspace, human_gates=[])
    (workspace / "state" / "strategy.md").unlink()
    assert "phase=merge" in mb(workspace, "status")


def test_redo_leaves_a_page_the_adapter_wrote(workspace):
    pages(workspace, 3)
    jdump(workspace / "state" / "pages.json", [{"id": "p0001", "via": "markdown"}, {"id": "p0002", "via": "transcribe"},
                                               {"id": "p0003"}])
    out = mb(workspace, "redo", "p0001", "p0002", "p0003", expect=1)
    assert "cleared 2 markers" in out and "NOT REDONE p0001" in out
    assert "check-page p0001" in out and "./mb init --force" in out
    trx = workspace / "work" / "en"
    assert (trx / "p0001.ok").exists() and not (trx / "p0002.ok").exists() and not (trx / "p0003.ok").exists()
    assert mb(workspace, "next", "transcribe") == "p0002 p0003"


def test_pages_done_at_ingest_skip_transcription(workspace):
    pages(workspace, 3)
    out = mb(workspace, "status")
    assert "phase=merge" in out and "pages=3/3" in out
    assert "transcribe" not in out


def test_hints_name_roles_not_agents(workspace):
    pages(workspace, 1)
    frozen(workspace)
    units(workspace, 1)
    out = mb(workspace, "status")
    assert "phase=translate" in out
    assert "./mb next translate" in out and "translator subagent" in out
    assert not re.search(r"uk-|page-transcriber|accuracy-reviewer", out)


def test_hint_runs_the_stage_for_a_cli_or_api_role(workspace):
    make_workspace(workspace, roles={"translator": {"backend": "cli"}})
    pages(workspace, 1)
    frozen(workspace)
    units(workspace, 1)
    assert "next: ./mb run translate" in mb(workspace, "status")
    make_workspace(workspace, backend="api")
    assert "next: ./mb run translate" in mb(workspace, "status")


def test_log_appends_a_stamped_line_without_starting_the_clock(workspace):
    mb(workspace, "log", "kept", "the  stars")
    lines = (workspace / "state" / "decisions.md").read_text(encoding="utf-8").splitlines()
    assert re.fullmatch(r"- \[minute 0, \d\d:\d\d\] kept the stars", lines[-1])
    assert not (workspace / "state" / "clock.json").exists()


def test_log_counts(workspace):
    assert mb(workspace, "log", "--count", "integrity") == "COUNTER integrity=1"
    assert mb(workspace, "log", "--count", "integrity", "3") == "COUNTER integrity=4"
    assert json.loads((workspace / "state" / "counters.json").read_text()) == {"integrity": 4}
    mb(workspace, "log", "--count", expect=1)


def _section(text, title):
    m = re.search(rf"^#+ {re.escape(title)}\n(.*?)(?=^#|\Z)", text, re.M | re.S)
    assert m, f"no section '{title}' in the report"
    return m.group(1).strip()


def test_report_lists_every_flag(workspace):
    pages(workspace, 2)
    for p, extra in (("p0001", {"suspect": True}), ("p0002", {"flags": ["drawing 2 cut at the gutter"], "nfig": 2})):
        f = workspace / "work" / "en" / f"{p}.ok"
        jdump(f, {**json.loads(f.read_text()), **extra})
    units(workspace, 2, translated=("u001", "u002"), edited=("u001",))
    out = workspace / "out" / "uk" / "u001.md"
    out.write_text("<!-- s:u001.001 -->\nТекст [нерозбірливо: слово].\n", encoding="utf-8")
    jdump(out.with_suffix(".ok"), {"sha": sha(out), "ssha": sha(workspace / "src" / "en" / "u001.md")})
    jdump(out.with_suffix(".edited"), {"sha": sha(out)})
    (workspace / "src" / "en" / "book.md").write_text("Do a double lift here.\n", encoding="utf-8")
    (workspace / "glossary" / "glossary.csv").write_text(
        "source,target,alts,forbidden,pos,lock,conf,note\ndouble lift,подвійний підйом,,,,N,low,\n", encoding="utf-8")
    jdump(workspace / "build" / "qa_summary.json", {
        "units": 2, "units_with_errors": ["u002"], "counts": {"WARN LATIN": 3}, "broken_checks": ["LATIN"],
        "variants": [{"term": "pass", "main": "пас", "n": 5, "minority": {"перекидка": [1, ["u002"]]}}]})
    (workspace / "out" / "notes").mkdir(parents=True)
    (workspace / "out" / "notes" / "u001.md").write_text("Wordplay on 'deck' kept as a pun.\n", encoding="utf-8")
    mb(workspace, "log", "--count", "integrity", "2")
    calls = [("translator", "m1", "high", 100, 50), ("translator", "m1", "high", 200, 70), ("reviewer", "m2", None, 10, None)]
    (workspace / "state" / "run_log.jsonl").write_text("".join(
        json.dumps({"role": r, "model": m, "effort": e, "tokens_in": i, "tokens_out": o}) + "\n" for r, m, e, i, o in calls))
    mb(workspace, "report")
    rep = (workspace / "build" / "REPORT.md").read_text(encoding="utf-8")
    assert _section(rep, "Pages that disagree with the witness") == "p0001"
    assert _section(rep, "Pages a transcriber marked for their figures") == "- p0002: drawing 2 cut at the gutter"
    assert _section(rep, "Units with illegible spots") == "u001"
    assert _section(rep, "Units not edited") == "u002"
    assert _section(rep, "Units not reviewed") == "u001 u002"
    assert _section(rep, "Units still failing the checks") == "u002"
    assert "LATIN" in _section(rep, "Checks reported broken (waived in too many units)")
    assert "pass: mostly «пас»" in _section(rep, "Term variants")
    assert "double lift → подвійний підйом" in _section(rep, "Coined terms used in this work (glossary conf=low)")
    assert "Wordplay on 'deck' kept as a pun." in rep
    assert _section(rep, "Counters") == "- integrity: 2"
    table = _section(rep, "Models and effort each role ran on (state/run_log.jsonl)")
    assert "| translator | m1 | high | 2 | 300 | 120 |" in table
    assert "| reviewer | m2 | - | 1 | 10 | 0 |" in table
    assert not re.search(r"English|Ukrainian|Apple|Vision|OCR", rep)


def test_report_names_the_model_that_served_each_call(workspace):
    pages(workspace, 1)
    recs = [{"role": "reviewer", "model": "asked-alias", "served_by": ["served-id"], "effort": "xhigh", "tokens_in": 1,
             "tokens_out": 2}, {"role": "translator", "model": "asked-only", "effort": "high", "tokens_in": 3, "tokens_out": 4}]
    (workspace / "state" / "run_log.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
    mb(workspace, "report")
    table = _section((workspace / "build" / "REPORT.md").read_text(encoding="utf-8"),
                     "Models and effort each role ran on (state/run_log.jsonl)")
    assert "| reviewer | served-id | xhigh | 1 | 1 | 2 |" in table and "asked-alias" not in table
    assert "| translator | asked-only | high | 1 | 3 | 4 |" in table


def test_review_waits_for_the_editor_while_its_pass_runs(workspace):
    make_workspace(workspace, editor_pass="on")
    units(workspace, 2)
    assert mb(workspace, "next", "edit") == "WAIT 2 units are not translated yet: u001 u002"
    assert mb(workspace, "next", "review").startswith("WAIT 2 units are not translated yet")
    units(workspace, 2, translated=("u001", "u002"))
    assert mb(workspace, "next", "review").startswith("WAIT 2 units are not edited yet, and the editor pass runs")
    units(workspace, 2, translated=("u001", "u002"), edited=("u002",))
    assert mb(workspace, "next", "review", "--n", "5") == "u002"
    make_workspace(workspace, editor_pass="off")
    assert mb(workspace, "next", "review") == "u001"
    units(workspace, 1, translated=("u001",), edited=("u001",), reviewed=("u001",))
    assert mb(workspace, "next", "review") == "DONE" and mb(workspace, "next", "edit") == "DONE"
    jdump(workspace / "state" / "units.json", [])
    assert mb(workspace, "next", "translate").startswith("WAIT no units yet")


def test_a_running_packet_keeps_its_claim(workspace):
    """The worker asks for the same stage after the claim's age passed the expiry: the runner kept the claim alive."""
    make_workspace(workspace, roles={"translator": {"backend": "cli", "command": [
        sys.executable, "-c", "import os, subprocess, sys, time; time.sleep(3); "
        f"r = subprocess.run([sys.executable, '-m', 'mbk', 'next', 'translate'], cwd={str(ENGINE)!r}, capture_output=True, "
        "text=True); open(os.path.join(os.environ['MB_WORK'], 'seen.txt'), 'w').write(r.stdout + r.stderr)", "{message}"]}})
    units(workspace, 1)
    frozen(workspace)
    mb(workspace, "run", "translate", "--n", "1", expect=1, env={"MB_CLAIM_SECONDS": "1.5"})
    assert (workspace / "seen.txt").read_text().strip() == "WAIT 1 items are still in flight"


def test_redo_sets_a_translation_aside_or_keeps_it(workspace):
    units(workspace, 2, translated=("u001", "u002"), edited=("u001",))
    out_dir = workspace / "out" / "uk"
    (out_dir / "u001.waive").write_text("NUMBER\tu001.001\tspelled out\n", encoding="utf-8")
    (workspace / "out" / "notes").mkdir(parents=True)
    (workspace / "out" / "notes" / "u001.md").write_text("DOUBT\tu001.001\tunclear\n", encoding="utf-8")
    out = mb(workspace, "redo", "u001")
    assert "moved the translations of 1 units to" in out and "out/uk/stale/" in out and "u001 will be translated again" in out
    (box,) = (out_dir / "stale").iterdir()
    assert sorted(f.name for f in box.iterdir()) == ["u001.edited", "u001.md", "u001.notes.md", "u001.ok", "u001.waive"]
    assert not (out_dir / "u001.md").exists() and not (workspace / "out" / "notes" / "u001.md").exists()
    assert mb(workspace, "next", "translate") == "u001"
    out = mb(workspace, "redo", "--keep", "u002")
    assert "cleared 1 markers" in out and (out_dir / "u002.md").exists() and not (out_dir / "u002.ok").exists()


def test_next_stops_when_the_prompts_were_installed_for_another_work(workspace, tmp_path):
    units(workspace, 1)
    env = {"MB_AGENTS_DIR": str(tmp_path / "installed")}
    assert mb(workspace, "next", "translate", env=env) == "u001"
    other = make_workspace(tmp_path / "another")
    mb(other, "agents", env=env)
    out = mb(workspace, "next", "translate", env=env, expect=1)
    assert "installed for the work at" in out and str(other.name) in out and "agents" in out
    mb(workspace, "agents", env=env)
    assert mb(workspace, "release", "u001") and mb(workspace, "next", "translate", env=env) == "u001"


def test_report_lists_waivers_and_skipped_pages(workspace):
    pages(workspace, 2)
    (workspace / "work" / "en" / "p0002.md").write_text(
        "<!-- page p0002 | printed 2 | starts_mid no | ends_mid no -->\n[[SKIP contents]]\n", encoding="utf-8")
    units(workspace, 2, translated=("u001", "u002"))
    (workspace / "out" / "uk" / "u002.waive").write_text(
        "NUMBER\tu002.001\tthe count is spelled out\nSEG_IDS\t*\tit was fine\n", encoding="utf-8")
    mb(workspace, "report")
    rep = (workspace / "build" / "REPORT.md").read_text(encoding="utf-8")
    assert _section(rep, "Pages left out ([[SKIP]])") == "- p0002: contents"
    assert _section(rep, "Waivers in force") == "- u002 NUMBER u002.001: the count is spelled out"
    assert _section(rep, "Waivers not honoured (structure is never waived)") == "- u002 SEG_IDS *: it was fine"
