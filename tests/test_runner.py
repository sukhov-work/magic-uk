"""./mb run end to end in throwaway workspaces: the api backend with the fake provider, the cli backend with a
stand-in agent. The role prompts come from a stub of mbk.agents loaded through sitecustomize, so these tests do
not depend on the prompt renderer. The texts are invented for the tests."""
import hashlib, json, os, signal, subprocess, sys, time
import pytest
import yaml
from conftest import ENGINE, mb

STUB = '''
import importlib.util, os, sys, types
m = types.ModuleType("mbk.agents")
def prompt(role, mode, start=None):
    d = os.environ.get("MB_STUB_PROMPTS", "")
    f = os.path.join(d, role + "." + mode + ".md")
    return open(f, encoding="utf-8").read() if d and os.path.exists(f) else "STUB PROMPT " + role + " " + mode
m.prompt = prompt
sys.modules["mbk.agents"] = m
here = os.path.dirname(os.path.abspath(__file__))
for d in sys.path[1:]:
    f = os.path.join(d or ".", "sitecustomize.py")
    if os.path.abspath(d or ".") != here and os.path.isfile(f):
        spec = importlib.util.spec_from_file_location("_next_sitecustomize", f)
        spec.loader.exec_module(importlib.util.module_from_spec(spec))
        break
'''

FAKE = '''
import json, os, pathlib, re, time
WS = pathlib.Path(os.environ["MB_WORK"])

def reply(system, msgs, **kw):
    text = msgs[-1]["content"]
    ids = re.search(r"^(?:Units|Pages): (.+)$", text, re.M).group(1).split()
    rec = WS / "calls.jsonl"
    calls = [json.loads(l) for l in rec.read_text(encoding="utf-8").splitlines()] if rec.exists() else []
    n = sum(1 for c in calls if c["ids"] == ids)
    out = {"u": "out/uk", "p": "work/en"}[ids[0][0]]
    with open(rec, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ids": ids, "n": n, "system": system, "images": len(msgs[-1]["images"]),
                            "source": "<<<SOURCE" in text, "target": "<<<TARGET" in text, "check": "<<<CHECK" in text,
                            "asks_notes": "<<<NOTES" in text, "notes_so_far": "<<<NOTES-SO-FAR" in text,
                            "refused": "waiver is taken only" in text, "text": text,
                            "exists": [(WS / out / (i + ".md")).exists() for i in ids]}) + "\\n")
    plan = json.loads((WS / "plan.json").read_text(encoding="utf-8")).get(ids[0], ["good"])
    step, *flags = plan[min(n, len(plan) - 1)].split("+")
    texts = json.loads((WS / "texts.json").read_text(encoding="utf-8"))
    if step == "rate":
        return {"error": "rate_limit", "wait": 0}
    if step == "reject":
        return {"error": "rejected"}
    if step == "slow":
        time.sleep(60)
    notes = lambda i: "\\n".join([texts.get("notes", {}).get(i, "")] + ([texts["waive"][i]] if "waive" in flags else []))
    body = "\\n".join("<<<FILE %s>>>\\n%s<<<END>>>" % (i, texts["good" if step == "cut" else step][i])
                     + ("" if i[0] == "p" else "\\n<<<NOTES %s>>>\\n%s\\n<<<END>>>" % (i, notes(i))) for i in ids)
    if step == "cut":
        return {"text": body.split("<<<END>>>")[0][:-20], "truncated": True}
    return {"text": body + "".join("\\nintegrity=" + x[1:] for x in flags if x.startswith("i")), "model": "fake-served"}
'''

AGENT = '''
import json, os, pathlib, re, subprocess, sys
WS = pathlib.Path(os.environ["MB_WORK"])
prompt_file, message, engine = sys.argv[1], sys.argv[2], sys.argv[3]
assert open(prompt_file, encoding="utf-8").read() == "STUB PROMPT translator agentic"
assert pathlib.Path.cwd() == WS
ids = re.search(r"Units: (.+)", message).group(1).split()
texts = json.loads((WS / "texts.json").read_text(encoding="utf-8"))
for i in ids:
    (WS / "out" / "uk" / (i + ".md")).write_text(texts["good"][i], encoding="utf-8")
    print(subprocess.run([sys.executable, "-m", "mbk", "check-unit", i], cwd=engine, capture_output=True, text=True).stdout)
print("OK " + " ".join(ids))
'''

SRC = {"u001": ["## The first count", "Deal 12 cards face down and remember the 17th card from the top."],
       "u002": ["## The second count", "Spread 24 cards in a ribbon and ask a spectator to touch any card."],
       "u003": ["## The last count", "Count 15 cards aloud, then turn over the 31st card with a flourish."]}
UK = {"u001": ["## Перший відлік", "Роздайте 12 карт сорочкою догори й запам'ятайте 17-ту карту згори."],
      "u002": ["## Другий відлік", "Розкладіть 24 карти стрічкою й попросіть глядача торкнутися будь-якої."],
      "u003": ["## Останній відлік", "Перелічіть уголос 15 карт, а тоді ефектно переверніть 31-шу карту."]}


def unit_file(u, blocks):
    return "\n\n".join(f"<!-- s:{u}.{k:03d} -->\n{b}" for k, b in enumerate(blocks, 1)) + "\n"


def texts(**extra):
    good = {u: unit_file(u, b) for u, b in UK.items()}
    t = {"good": good, "bad": {u: x.replace(n, "") for (u, x), n in zip(good.items(), ("12 ", "24 ", "15 "))},
         "edited": {u: x.replace("й ", "і ") for u, x in good.items()}, "notes": {"u001": "TERM\tcount\tвідлік"},
         "waive": {"u002": "WAIVE\tNUMBER\tu002.002\tthe count is spelled out in this edition"}}
    t.update(extra)
    return t


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


@pytest.fixture
def env(tmp_path):
    d = tmp_path / "stub"
    d.mkdir()
    (d / "sitecustomize.py").write_text(STUB)
    return {"PYTHONPATH": str(d), "ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": ""}


def setup(ws, roles, plan=None, units=("u001", "u002", "u003"), **profile):
    p = yaml.safe_load((ws / "profile.yaml").read_text(encoding="utf-8"))
    (ws / "fake.py").write_text(FAKE, encoding="utf-8")
    for r in roles.values():
        if r.get("provider") == "fake":
            r.setdefault("script", str(ws / "fake.py"))
            r.setdefault("retry_delay", 0.01)
    p.update({"roles": roles, "words_per_packet": 50, **profile})
    (ws / "profile.yaml").write_text(yaml.safe_dump(p, allow_unicode=True), encoding="utf-8")
    (ws / "src" / "en").mkdir(parents=True)
    (ws / "state").mkdir()
    for u in units:
        (ws / "src" / "en" / f"{u}.md").write_text(unit_file(u, SRC[u]), encoding="utf-8")
    (ws / "state" / "units.json").write_text(json.dumps(
        [{"id": u, "title": "Counts > " + SRC[u][0][3:], "pages": ["p0001", "p0001"], "words": 40, "figs": 0} for u in units]))
    (ws / "glossary" / "glossary.csv").write_text("source,target,alts,forbidden,pos,lock,conf,note\n", encoding="utf-8")
    (ws / "plan.json").write_text(json.dumps(plan or {}))
    (ws / "texts.json").write_text(json.dumps(texts(), ensure_ascii=False), encoding="utf-8")
    mb(ws, "freeze")
    return ws


def calls(ws):
    f = ws / "calls.jsonl"
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def runlog(ws):
    return [json.loads(l) for l in (ws / "state" / "run_log.jsonl").read_text(encoding="utf-8").splitlines()]


def claims(ws):
    d = ws / "work" / "claims"
    return sorted(f.name for f in d.iterdir()) if d.exists() else []


def api(role):
    return {role: {"backend": "api", "provider": "fake"}}


def test_translate_repairs_continues_after_a_cut_and_retries_a_rate_limit(workspace, env):
    ws = setup(workspace, api("translator"), {"u001": ["good+i2"], "u002": ["bad", "good"], "u003": ["cut", "rate", "good"]})
    out = mb(ws, "run", "translate", "--n", "2", env=env)
    assert out.splitlines()[-1].startswith("RUN translate: done=3 failed=0 minutes=")
    t = texts()
    for u in ("u001", "u002", "u003"):
        f = ws / "out" / "uk" / f"{u}.md"
        assert f.read_text(encoding="utf-8") == t["good"][u]
        assert json.loads(f.with_suffix(".ok").read_text())["sha"] == sha(f)
    c = calls(ws)
    u2 = [x for x in c if x["ids"] == ["u002"]]
    assert [x["check"] for x in u2] == [False, True] and u2[1]["target"] and u2[1]["source"]
    u3 = [x for x in c if x["ids"] == ["u003"]]
    assert len(u3) == 3 and u3[1]["exists"] == [False], "a reply cut off by the output limit was written"
    assert all(x["system"] == "STUB PROMPT translator api" and x["source"] for x in c)
    assert "TERM\tcount\tвідлік" in (ws / "out" / "notes" / "u001.md").read_text(encoding="utf-8")
    log = runlog(ws)
    assert {k for k in log[0]} >= {"time", "stage", "role", "backend", "provider", "model", "effort", "ids", "seconds",
                                   "tokens_in", "tokens_out", "outcome"}
    assert {x["outcome"].split(":")[0] for x in log} == {"ok", "truncated", "retry"}
    assert all((x["stage"], x["role"], x["backend"], x["provider"]) == ("translate", "translator", "api", "fake") for x in log)
    assert claims(ws) == [] and not (ws / "state" / "run.translate.json").exists()
    assert json.loads((ws / "state" / "counters.json").read_text())["integrity"] == 2


def test_a_waiver_is_taken_only_after_a_repair_failed_on_that_error(workspace, env):
    ws = setup(workspace, api("translator"), {"u002": ["bad+waive", "bad", "bad+waive"]}, units=("u002",))
    assert mb(ws, "run", "translate", env=env).splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    assert (ws / "out" / "uk" / "u002.waive").read_text(encoding="utf-8") == \
        "NUMBER\tu002.002\tthe count is spelled out in this edition\n"
    assert [(x["check"], x["refused"]) for x in calls(ws)] == [(False, False), (True, True), (True, False)]
    assert not (ws / "out" / "notes" / "u002.md").exists()


def test_a_unit_that_keeps_failing_is_listed_and_a_second_run_finishes_it(workspace, env):
    ws = setup(workspace, api("translator"), {"u002": ["bad"]}, repair_rounds=1)
    out = mb(ws, "run", "translate", "--n", "2", env=env, expect=1)
    assert out.splitlines()[-1].startswith("RUN translate: done=2 failed=1 (u002) minutes=")
    assert "u002:" in out and claims(ws) == []
    assert len([x for x in calls(ws) if x["ids"] == ["u002"]]) == 4
    first = (ws / "out" / "uk" / "u001.ok").read_text()
    (ws / "plan.json").write_text(json.dumps({"u002": ["good"]}))
    out = mb(ws, "run", "translate", env=env)
    assert out.splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    assert (ws / "out" / "uk" / "u001.ok").read_text() == first
    last = [x for x in calls(ws) if x["ids"] == ["u002"]][-1]
    assert last["check"] and last["exists"] == [True], "the second run repairs the file the first one left"


def test_a_rejected_request_is_retried_once_then_failed(workspace, env):
    ws = setup(workspace, api("translator"), {"u001": ["reject"]}, units=("u001",))
    out = mb(ws, "run", "translate", env=env, expect=1)
    assert "fake rejected" in out and out.splitlines()[-1].startswith("RUN translate: done=0 failed=1 (u001)")
    assert len(calls(ws)) == 2 and [x["outcome"] for x in runlog(ws)] == ["error: fake rejected"] * 2


def test_the_rendered_api_prompt_is_the_system_text(workspace, env):
    ws = setup(workspace, api("translator"), units=("u001",))
    e = {k: v for k, v in env.items() if k != "PYTHONPATH"}
    e["MB_AGENTS_DIR"] = str(workspace.parent / "agents-out")
    assert mb(ws, "run", "translate", env=e).splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    system = calls(ws)[0]["system"]
    assert "STUB" not in system and "<<<FILE" in system


def test_limit_stops_after_k_packets(workspace, env):
    ws = setup(workspace, api("translator"))
    out = mb(ws, "run", "translate", "--limit", "1", env=env)
    assert out.splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    assert sorted(f.name for f in (ws / "out" / "uk").glob("*.md")) == ["u001.md"] and claims(ws) == []


def test_claude_code_backend_is_not_run_here(workspace, env):
    setup(workspace, {}, units=("u001",))
    out = mb(workspace, "run", "translate", env=env, expect=2)
    assert "claude-code backend" in out and "./mb next translate" in out


def test_claims_of_an_interrupted_run_are_given_back(workspace, env):
    ws = setup(workspace, api("translator"), units=("u001",))
    dead = subprocess.Popen(["true"])
    dead.wait()
    (ws / "work" / "claims").mkdir(parents=True)
    (ws / "work" / "claims" / "u001.translate").write_text(json.dumps({"t": time.time(), "state": [False] * 3}))
    (ws / "state" / "run.translate.json").write_text(json.dumps({"pid": dead.pid, "ids": ["u001"]}))
    out = mb(ws, "run", "translate", env=env)
    assert "gave back 1 claims" in out and out.splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    (ws / "state" / "run.translate.json").write_text(json.dumps({"pid": os.getpid(), "ids": []}))
    assert "already running" in mb(ws, "run", "translate", env=env, expect=1)


def test_interrupt_gives_claims_back_and_the_next_run_continues(workspace, env):
    ws = setup(workspace, api("translator"), {"u001": ["slow"]}, units=("u001",))
    e = dict(os.environ, MB_WORK=str(ws), PYTHONUNBUFFERED="1", **env)
    p = subprocess.Popen([sys.executable, "-m", "mbk", "run", "translate"], cwd=str(ENGINE), env=e,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.time() + 60
    while not calls(ws) and time.time() < deadline:
        time.sleep(0.2)
    assert claims(ws) == ["u001.translate"]
    p.send_signal(signal.SIGINT)
    out = p.communicate(timeout=30)[0]
    assert p.returncode == 130 and "interrupted" in out
    assert claims(ws) == [] and not (ws / "state" / "run.translate.json").exists()
    (ws / "plan.json").write_text(json.dumps({}))
    assert mb(ws, "run", "translate", env=env).splitlines()[-1].startswith("RUN translate: done=1 failed=0")


def translated(ws, units=("u001",)):
    t = texts()
    (ws / "out" / "uk").mkdir(parents=True, exist_ok=True)
    for u in units:
        (ws / "out" / "uk" / f"{u}.md").write_text(t["good"][u], encoding="utf-8")
    mb(ws, "check-unit", *units)
    return t


def start_run(ws, env, stage, sig):
    """Starts ./mb run STAGE, waits until the fake has taken its second request, and sends sig."""
    e = dict(os.environ, MB_WORK=str(ws), PYTHONUNBUFFERED="1", **env)
    p = subprocess.Popen([sys.executable, "-m", "mbk", "run", stage], cwd=str(ENGINE), env=e,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.time() + 60
    while len(calls(ws)) < 2 and time.time() < deadline:
        time.sleep(0.2)
    p.send_signal(sig)
    return p, p.communicate(timeout=30)[0]


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGKILL])
def test_a_stopped_edit_gives_the_translation_back(workspace, env, sig):
    ws = setup(workspace, api("editor"), {"u001": ["bad", "slow", "edited"]}, units=("u001",))
    t = translated(ws)
    f = ws / "out" / "uk" / "u001.md"
    p, out = start_run(ws, env, "edit", sig)
    if sig == signal.SIGINT:
        assert p.returncode == 130 and "interrupted" in out
    else:
        assert f.read_text(encoding="utf-8") == t["bad"]["u001"] and not f.with_suffix(".ok").exists()
        out = mb(ws, "run", "edit", env=env)
        assert "gave back 1 claims" in out and out.splitlines()[-1].startswith("RUN edit: done=1 failed=0")
        assert json.loads(f.with_suffix(".edited").read_text())["sha"] == sha(f)
    assert claims(ws) == [] and not list((ws / "work" / "snap").glob("*"))
    assert f.read_text(encoding="utf-8") == (t["good"]["u001"] if sig == signal.SIGINT else t["edited"]["u001"])
    assert json.loads(f.with_suffix(".ok").read_text())["sha"] == sha(f)


def test_edit_sees_only_the_target_and_a_failed_edit_keeps_the_translation(workspace, env):
    roles = {**api("editor"), **api("reviewer")}
    ws = setup(workspace, roles, {"u001": ["edited"], "u002": ["bad"]}, units=("u001", "u002"), repair_rounds=1,
               editor_pass="off")
    t = texts()
    (ws / "out" / "uk").mkdir(parents=True)
    for u in ("u001", "u002"):
        (ws / "out" / "uk" / f"{u}.md").write_text(t["good"][u], encoding="utf-8")
    mb(ws, "check-unit", "u001", "u002")
    out = mb(ws, "run", "edit", "--n", "2", env=env, expect=1)
    assert out.splitlines()[-1].startswith("RUN edit: done=1 failed=1 (u002)")
    f1, f2 = ws / "out" / "uk" / "u001.md", ws / "out" / "uk" / "u002.md"
    assert f1.read_text(encoding="utf-8") == t["edited"]["u001"]
    assert json.loads(f1.with_suffix(".edited").read_text())["sha"] == sha(f1)
    assert f2.read_text(encoding="utf-8") == t["good"]["u002"], "the failed edit did not restore the translation"
    assert json.loads(f2.with_suffix(".ok").read_text())["sha"] == sha(f2)
    edits = [x for x in calls(ws) if x["system"] == "STUB PROMPT editor api"]
    assert edits and all(x["target"] and not x["source"] for x in edits)
    (ws / "plan.json").write_text(json.dumps({"u001": ["edited"], "u002": ["good"]}))
    (ws / "out" / "notes" / "u001.md").write_text("DOUBT\tu001.002\tfrom the top or the bottom?\n", encoding="utf-8")
    t["notes"] = {"u001": "RESOLVED\tu001.002\tthe source says from the top"}
    (ws / "texts.json").write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    assert mb(ws, "run", "review", env=env).splitlines()[-1].startswith("RUN review: done=2 failed=0")
    reviews = {x["ids"][0]: x for x in calls(ws) if x["system"] == "STUB PROMPT reviewer api"}
    assert len(reviews) == 2 and all(x["target"] and x["source"] for x in reviews.values())
    assert reviews["u001"]["notes_so_far"] and not reviews["u002"]["notes_so_far"]
    assert (ws / "out" / "notes" / "u001.md").read_text(encoding="utf-8").splitlines() == \
        ["DOUBT\tu001.002\tfrom the top or the bottom?", "RESOLVED\tu001.002\tthe source says from the top"]
    assert json.loads(f1.with_suffix(".reviewed").read_text())["sha"] == sha(f1)


def test_cli_backend_runs_one_process_per_packet_and_keeps_its_log(workspace, env, tmp_path):
    agent = tmp_path / "agent.py"
    agent.write_text(AGENT)
    roles = {"translator": {"backend": "cli",
                            "command": [sys.executable, str(agent), "{prompt_file}", "{message}", "{engine}"]}}
    ws = setup(workspace, roles, units=("u001", "u002"))
    out = mb(ws, "run", "translate", "--n", "2", env=env)
    assert out.splitlines()[-1].startswith("RUN translate: done=2 failed=0")
    logs = sorted((ws / "work" / "logs").glob("translate-*.log"))
    assert len(logs) == 2 and all("OK u00" in f.read_text() for f in logs)
    log = runlog(ws)
    assert [(x["backend"], x["outcome"]) for x in log] == [("cli", "exit 0")] * 2 and sorted(x["ids"][0] for x in log) == ["u001", "u002"]


BINARY = '''
import json, os, pathlib, re, shlex, subprocess, sys
name = pathlib.Path(sys.argv[0]).name
msg = sys.stdin.read()
WS = pathlib.Path(os.environ["MB_WORK"])
rule = next((x for x in sys.argv if x.startswith("Bash(")), "")
words = shlex.split(rule[len("Bash("):-len(" *)")]) if rule else [os.environ["STAND_IN_MB"], "-w", str(WS)]
seen = {"argv": sys.argv[1:], "stdin": msg, "cwd": os.getcwd(), "words": words,
        "env": {k: os.environ.get(k) for k in ("CLAUDE_CODE_DISABLE_ADVISOR_TOOL", "MB_CWD", "PYTHONDONTWRITEBYTECODE")}}
pf = next((sys.argv[i + 1] for i, x in enumerate(sys.argv) if x == "--append-system-prompt-file"), "")
seen["prompt"] = open(pf, encoding="utf-8").read() if pf else ""
(WS / ("seen-" + name + ".json")).write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
texts = json.loads((WS / "texts.json").read_text(encoding="utf-8"))
for i in re.search(r"Units: (.+)", msg).group(1).split():
    pathlib.Path("out", "uk", i + ".md").write_text(texts["good"][i], encoding="utf-8")
    # what the engine's mb script does with the words of the allowed prefix: cd to the engine, run python -m mbk
    subprocess.run([sys.executable, "-m", "mbk", *words[1:], "check-unit", i], cwd=os.path.dirname(words[0]),
                   capture_output=True)
if name == "claude":
    print(json.dumps([{"type": "system", "subtype": "init"},
                      {"type": "result", "result": "OK u001 integrity=1", "session_id": "s-1",
                       "modelUsage": {"stand-in-model": {}},
                       "usage": {"input_tokens": 10, "cache_read_input_tokens": 5, "output_tokens": 20}}]))
else:
    print(json.dumps({"type": "thread.started", "thread_id": "t-1"}))
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 30, "cached_input_tokens": 0, "output_tokens": 40}}))
'''


def stand_ins(tmp_path, env):
    """claude and codex on PATH as stand-ins that record how they were started and run the engine's check."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("claude", "codex"):
        (bin_dir / name).write_text(f"#!{sys.executable}\n" + BINARY)
        (bin_dir / name).chmod(0o755)
    return dict(env, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"], STAND_IN_MB=str(ENGINE / "mb"))


def test_claude_and_codex_presets_with_stand_in_binaries(workspace, env, tmp_path):
    e = stand_ins(tmp_path, env)
    roles = {"translator": {"backend": "cli"},
             "editor": {"backend": "cli", "command": "codex", "model": "placeholder-model", "effort": "low"}}
    ws = setup(workspace, roles, units=("u001",))
    w = str(ws.resolve())
    assert mb(ws, "run", "translate", env=e).splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    c = json.loads((ws / "seen-claude.json").read_text())
    pf = str(ws.resolve() / "work" / "logs" / "translator.prompt.md")
    assert c["argv"] == ["-p", "--safe-mode", "--model", "claude-opus-5-5", "--effort", "xhigh",
                         "--append-system-prompt-file", pf, "--permission-mode", "acceptEdits", "--permission-prompts",
                         "none", "--settings", '{"permissions": {"blockWritesOutsideWorkingDirectories": true}}',
                         "--allowedTools", "Read", "Glob", "Grep", f"Bash({ENGINE / 'mb'} -w {w} *)",
                         "--output-format", "json"]
    assert c["stdin"] == "Units: u001" and c["cwd"] == w and c["words"] == [str(ENGINE / "mb"), "-w", w]
    assert c["env"] == {"CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1", "MB_CWD": w, "PYTHONDONTWRITEBYTECODE": "1"}, \
        "a claude worker runs without the advisor unless its role allows it, and writes no bytecode into the engine"
    assert json.loads((ws / "state" / "counters.json").read_text())["integrity"] == 1
    (ws / "texts.json").write_text(json.dumps(texts(good={"u001": texts()["edited"]["u001"]}), ensure_ascii=False))
    out = mb(ws, "run", "edit", env=e, expect=1)
    assert out.splitlines()[-1].startswith("RUN edit: done=0 failed=1"), "a worker that exits 0 without the edited marker is not done"
    x = json.loads((ws / "seen-codex.json").read_text())
    assert x["argv"][:6] == ["exec", "--ignore-user-config", "--model", "placeholder-model", "-c", 'model_reasoning_effort="low"']
    tmp = w + "/work/tmp"
    for k, v in (("MB_WORK", w), ("MB_CWD", w), ("PYTHONDONTWRITEBYTECODE", "1"), ("TMPDIR", tmp), ("TMPPREFIX", tmp + "/zsh")):
        assert f"shell_environment_policy.set.{k}={json.dumps(v)}" in x["argv"], k
    for k in ("exclude_slash_tmp", "exclude_tmpdir_env_var"):
        assert f"sandbox_workspace_write.{k}=true" in x["argv"], "other works may lie in the temporary folders"
    assert (ws / "work" / "tmp").is_dir()
    assert x["argv"][x["argv"].index("--cd") + 1] == w and "--add-dir" not in x["argv"] and x["argv"][-1] == "-"
    assert x["argv"][x["argv"].index("--sandbox") + 1] == "workspace-write" and x["cwd"] == w
    assert x["stdin"].startswith("STUB PROMPT editor agentic") and x["stdin"].endswith("\n\n---\n\nUnits: u001")
    log = runlog(ws)
    assert (log[0]["tokens_in"], log[0]["tokens_out"], log[0]["session"], log[0]["served_by"]) == \
        (15, 20, "s-1", ["stand-in-model"])
    assert "the agent's last words" in out
    assert (log[1]["tokens_in"], log[1]["tokens_out"], log[1]["session"]) == (30, 40, "t-1")
    p = yaml.safe_load((ws / "profile.yaml").read_text(encoding="utf-8"))
    p["roles"]["translator"]["advisor"] = True
    (ws / "profile.yaml").write_text(yaml.safe_dump(p, allow_unicode=True), encoding="utf-8")
    note = "Repair: write «відлік» for 'count' everywhere."
    out = mb(ws, "run", "translate", "--ids", "u001", "--note", note, env=dict(e, CLAUDE_CODE_DISABLE_ADVISOR_TOOL=""))
    assert out.splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    c = json.loads((ws / "seen-claude.json").read_text())
    assert c["stdin"] == "Units: u001\n" + note and c["env"]["CLAUDE_CODE_DISABLE_ADVISOR_TOOL"] != "1"


@pytest.mark.parametrize("where", ["two words/w", "робота/w"])
def test_a_workspace_anywhere_gets_one_engine_command_a_shell_reads_whole(tmp_path, env, where):
    from conftest import make_workspace
    ws = setup(make_workspace(tmp_path / where), {"translator": {"backend": "cli"}}, units=("u001",))
    e = {k: v for k, v in stand_ins(tmp_path, env).items() if k != "PYTHONPATH"}
    assert mb(ws, "run", "translate", env=e).splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    c = json.loads((ws / "seen-claude.json").read_text(encoding="utf-8"))
    w = str(ws.resolve())
    rule = next(x for x in c["argv"] if x.startswith("Bash("))
    prefix = rule[len("Bash("):-len(" *)")]
    assert "'" in prefix and c["words"] == [str(ENGINE / "mb"), "-w", w] and c["cwd"] == w
    said = subprocess.run(["sh", "-c", 'printf "%s\\n" ' + prefix + " check-unit u001"], capture_output=True)
    assert said.stdout.decode("utf-8").splitlines() == [str(ENGINE / "mb"), "-w", w, "check-unit", "u001"]
    t = c["prompt"]
    assert f"`{prefix} check-unit uNNN`" in t and t.count(" -w ") == t.count(prefix) and "./mb" not in t
    assert "Write `out/uk/uNNN.md`" in t and f"`{ENGINE}/packs/lang/uk/STYLE_GUIDE.md`" in t


def test_cli_timeout_kills_the_process(workspace, env):
    roles = {"translator": {"backend": "cli", "timeout_minutes": 0.02,
                            "command": [sys.executable, "-c", "import time; time.sleep(120)", "{message}"]}}
    ws = setup(workspace, roles, units=("u001",))
    t0 = time.time()
    out = mb(ws, "run", "translate", env=env, expect=1)
    assert time.time() - t0 < 60 and "timeout after 0.02 min" in out
    assert [x["outcome"] for x in runlog(ws)] == ["timeout after 0.02 min"] * 2


OCR_LINES = ["The ace rises to the top of the deck while the spectator watches",
             "every move of your hands and still sees nothing at all happen",
             "Riffle shuffle twice before squaring for patter",
             "Square the cards and hold them in the left hand ready to deal",
             "Count four cards onto the table and turn the last one face up"]


def page(lines, fig=True):
    body = " ".join(lines)
    return "<!-- page p0001 | printed 7 | starts_mid no | ends_mid no -->\n\n" + body + \
        ("\n\n[[FIG box=10,60,50,90 | n=- | cap=the rising ace]]" if fig else "") + "\n"


def test_transcribe_sends_warnings_back_once_with_the_contact_sheet(workspace, env):
    import cv2, numpy as np
    ws = setup(workspace, {"transcriber": {"backend": "api", "provider": "fake"}}, {"p0001": ["page1", "page2"]}, units=())
    w = ws / "work"
    for d in ("clean", "view", "ocr", "cand"):
        (w / d).mkdir(parents=True, exist_ok=True)
    img = np.full((1600, 1200, 3), 255, np.uint8)
    cv2.rectangle(img, (200, 1000), (550, 1400), (0, 0, 0), 6)
    cv2.imwrite(str(w / "clean" / "p0001.jpg"), img)
    cv2.imwrite(str(w / "view" / "p0001.jpg"), img)
    lines = [{"t": t, "b": [100, 100 + 60 * k, 1100, 140 + 60 * k], "c": 0.95} for k, t in enumerate(OCR_LINES)]
    (w / "ocr" / "p0001.json").write_text(json.dumps({"lines": lines, "w": 1200, "h": 1600}))
    (w / "ocr" / "p0001.txt").write_text("\n".join(f"y{6 + 4 * k:02d} x08 | {t}" for k, t in enumerate(OCR_LINES)))
    (w / "cand" / "p0001.json").write_text("[]")
    (ws / "state" / "pages.json").write_text(json.dumps([{"id": "p0001"}]))
    t = texts(page1={"p0001": page(OCR_LINES[:2] + OCR_LINES[3:])}, page2={"p0001": page(OCR_LINES)})
    (ws / "texts.json").write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    out = mb(ws, "run", "transcribe", env=env)
    assert out.splitlines()[-1].startswith("RUN transcribe: done=1 failed=0")
    c = calls(ws)
    assert [(x["n"], x["images"], x["check"]) for x in c] == [(0, 1, False), (1, 2, True)]
    assert c[0]["system"] == "STUB PROMPT transcriber api" and not any(x["asks_notes"] for x in c)
    f = w / "en" / "p0001.md"
    assert f.read_text(encoding="utf-8") == page(OCR_LINES) and json.loads(f.with_suffix(".ok").read_text())["sha"] == sha(f)


def test_ids_and_note_send_named_units_back_through_the_api(workspace, env):
    ws = setup(workspace, {**api("translator"), **api("editor")}, {"u002": ["edited"], "u001": ["bad", "bad", "edited"]},
               units=("u001", "u002", "u003"), repair_rounds=0)
    t = translated(ws, ("u001", "u002", "u003"))
    keep = {u: (ws / "out" / "uk" / f"{u}.ok").read_text() for u in ("u001", "u003")}
    note = "Repair: write «відлік» for 'count' everywhere."
    out = mb(ws, "run", "translate", "--ids", "u002", "--note", note, env=env)
    assert out.splitlines()[-1].startswith("RUN translate: done=1 failed=0") and "directed: u002" in out
    c = calls(ws)
    assert [x["ids"] for x in c] == [["u002"]] and c[0]["source"] and c[0]["target"]
    assert note in c[0]["text"].split("\n=====")[0], "the note comes before the material"
    f = ws / "out" / "uk" / "u002.md"
    assert f.read_text(encoding="utf-8") == t["edited"]["u002"] and json.loads(f.with_suffix(".ok").read_text())["sha"] == sha(f)
    assert {u: (ws / "out" / "uk" / f"{u}.ok").read_text() for u in ("u001", "u003")} == keep
    assert claims(ws) == [] and runlog(ws)[-1]["served_by"] == ["fake-served"]
    out = mb(ws, "run", "edit", "--ids", "u001", "--note", "Redo: keep the counts in digits.", env=env, expect=1)
    assert out.splitlines()[-1].startswith("RUN edit: done=0 failed=1 (u001)")
    f = ws / "out" / "uk" / "u001.md"
    assert f.read_text(encoding="utf-8") == t["good"]["u001"], "a failed directed edit gives the translation back"
    assert json.loads(f.with_suffix(".ok").read_text())["sha"] == sha(f) and not f.with_suffix(".edited").exists()
    out = mb(ws, "run", "edit", "--ids", "u001", env=env)
    assert out.splitlines()[-1].startswith("RUN edit: done=1 failed=0")
    assert json.loads(f.with_suffix(".edited").read_text())["sha"] == sha(f) and claims(ws) == []


def test_ids_refuse_what_the_stage_cannot_take(workspace, env):
    ws = setup(workspace, {**api("translator"), **api("editor"), **api("transcriber")}, units=("u001", "u002"))
    translated(ws, ("u001",))
    assert "goes only with --ids" in mb(ws, "run", "translate", "--note", "Repair: x", env=env, expect=1)
    assert "u009: no such unit" in mb(ws, "run", "translate", "--ids", "u009", env=env, expect=1)
    assert "u002: not translated yet" in mb(ws, "run", "edit", "--ids", "u002", env=env, expect=1)
    (ws / "work" / "claims").mkdir(parents=True)
    (ws / "work" / "claims" / "u001.review").write_text(json.dumps({"t": time.time(), "state": [True, False, False]}))
    assert "u001: claimed by another worker" in mb(ws, "run", "edit", "--ids", "u001", env=env, expect=1)
    (ws / "state" / "pages.json").write_text(json.dumps([{"id": "p0001", "via": "markdown"}]))
    assert "NOT REDONE p0001" in mb(ws, "run", "transcribe", "--ids", "p0001", env=env, expect=1)
    assert calls(ws) == []


def test_the_editor_gets_no_source_text_before_its_unit(workspace, env):
    ws = setup(workspace, api("editor"), {"u002": ["edited"]}, units=("u001", "u002"))
    translated(ws, ("u002",))
    before = SRC["u001"][1]
    assert before in mb(ws, "brief", "u002") and before not in mb(ws, "brief", "u002", "--target-only")
    assert mb(ws, "run", "edit", env=env).splitlines()[-1].startswith("RUN edit: done=1 failed=0")
    (x,) = calls(ws)
    assert x["ids"] == ["u002"] and not x["source"] and not any(b in x["text"] for b in SRC["u001"] + SRC["u002"])
    assert "TEXT JUST BEFORE" not in x["text"] and not any(SRC[u][0][3:] in x["text"] for u in SRC), "titles are source text"
    translated(ws, ("u001",))
    assert UK["u001"][1] in mb(ws, "brief", "u002", "--target-only"), "a translated unit before it is context"


def test_a_waiver_for_structure_is_refused_and_the_repair_says_so(workspace, env):
    ws = setup(workspace, api("translator"), {"u002": ["short+waive", "short+waive", "good"]}, units=("u002",))
    t = texts(short={"u002": unit_file("u002", UK["u002"][:1])}, waive={"u002": "WAIVE\tSEG_IDS\tu002\tone block is enough"})
    (ws / "texts.json").write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    assert mb(ws, "run", "translate", env=env).splitlines()[-1].startswith("RUN translate: done=1 failed=0")
    c = calls(ws)
    assert [x["check"] for x in c] == [False, True, True]
    assert all("Your waiver for SEG_IDS was refused" in x["text"] and not x["refused"] for x in c[1:])
    assert not (ws / "out" / "uk" / "u002.waive").exists()


def test_paths_the_engine_prints_to_a_headless_worker_are_valid_from_its_workspace(workspace, env):
    ws = setup(workspace, api("translator"), units=("u001",))
    assert "--- SOURCE: src/en/u001.md -> write out/uk/u001.md ---" in mb(ws, "brief", "u001", env={"MB_CWD": str(ws.resolve())})
    w = str(ws.resolve())
    assert f"--- SOURCE: {w}/src/en/u001.md -> write {w}/out/uk/u001.md ---" in mb(ws, "brief", "u001")
