"""cli backend: one headless agent process per packet. The process gets the role prompt and one message (the ids,
the view mode for transcription, an orchestrator's note line), starts in the workspace with MB_WORK set, edits
the files there and runs the engine by its absolute path for this work only (C.mb_cmd(C.WS)). It may write only
inside the workspace: the claude preset allows no other shell command and refuses file writes elsewhere, the
codex preset's sandbox makes the workspace its only writable folder. Presets: claude (Claude Code) and
codex (Codex CLI); a list in the profile runs any other agent, with {prompt_file} {message} {model} {effort}
{workspace} {engine} filled in. Output goes to work/logs/."""
import itertools, json, os, signal, subprocess, threading, time
from .. import common as C
from . import count_integrity, integrity, log, prompt

PROCS, _procs_lock, _seq = set(), threading.Lock(), itertools.count(1)
CLAUDE_SETTINGS = '{"permissions": {"blockWritesOutsideWorkingDirectories": true}}'


def env():
    """What a worker process adds to the environment: its work, the folder it starts in (paths the engine prints are
    relative to it), and no bytecode written into the engine folder."""
    return {"MB_WORK": str(C.WS), "MB_CWD": str(C.WS), "PYTHONDONTWRITEBYTECODE": "1"}


def tools():
    """Claude's allow rules: the file tools, and the shell for the engine on this work only. Edits need no rule:
    acceptEdits approves them inside the workspace, and nothing approves one outside it."""
    return ["Read", "Glob", "Grep", f"Bash({C.mb_cmd(C.WS)} *)"]


def message(stage, ids, note=""):
    """The delegation message: the ids, the view mode for transcription, and the orchestrator's note line."""
    head = (f"Pages: {' '.join(ids)}\nView mode: {C.cfg()['view_mode']}." if stage == "transcribe"
            else f"Units: {' '.join(ids)}")
    return head + (f"\n{note}" if note else "")


def claude(s, prompt_file, msg):
    """-p reads the message from stdin; --safe-mode keeps CLAUDE.md files, hooks and MCP servers away. A command or
    a write the rules do not approve would prompt, and with --permission-prompts none it is refused."""
    a = ["claude", "-p", "--safe-mode", "--model", s["model"]]
    if s["effort"]:
        a += ["--effort", s["effort"]]
    a += ["--append-system-prompt-file", str(prompt_file), "--permission-mode", "acceptEdits",
          "--permission-prompts", "none", "--settings", CLAUDE_SETTINGS, "--allowedTools", *tools(),
          "--output-format", "json"]
    return a, msg


def codex(s, prompt_file, msg, last):
    """exec reads the prompt from stdin ('-'); the role prompt leads it. --ignore-user-config keeps the user's MCP
    servers, shell policy and extra writable folders away (auth still comes from CODEX_HOME). workspace-write lets
    commands read the whole disk and write only in --cd, the workspace: /tmp and $TMPDIR are taken out of it, since
    other works may lie there, and the shell's temporary files go to work/tmp/ instead."""
    tmp = C.WORK / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    a = ["codex", "exec", "--ignore-user-config", "--model", s["model"]]
    if s["effort"]:
        a += ["-c", f'model_reasoning_effort="{s["effort"]}"']
    a += ["--sandbox", "workspace-write", "-c", 'approval_policy="never"', "-c", "project_doc_max_bytes=0",
          "-c", "sandbox_workspace_write.exclude_slash_tmp=true", "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true"]
    for k, v in dict(env(), TMPDIR=str(tmp), TMPPREFIX=str(tmp / "zsh")).items():
        a += ["-c", f"shell_environment_policy.set.{k}=" + json.dumps(v)]
    a += ["--cd", str(C.WS), "--skip-git-repo-check", "--json", "--color", "never",
          "--output-last-message", str(last), "-"]
    return a, prompt_file.read_text(encoding="utf-8") + "\n\n---\n\n" + msg


def custom(s, prompt_file, msg):
    """The message goes in place of {message}, or on stdin when the command has no {message}."""
    sub = {"{prompt_file}": str(prompt_file), "{message}": msg, "{model}": s["model"], "{effort}": s["effort"],
           "{workspace}": str(C.WS), "{engine}": str(C.ENGINE)}
    a = []
    for x in s["command"]:
        x = str(x)
        for k, v in sub.items():
            x = x.replace(k, v)
        a.append(x)
    return a, None if any("{message}" in str(x) for x in s["command"]) else msg


def command(s, prompt_file, msg, last):
    if s["command"] == "claude":
        return claude(s, prompt_file, msg)
    if s["command"] == "codex":
        return codex(s, prompt_file, msg, last)
    return custom(s, prompt_file, msg)


def run(stage, ids, s, note=""):
    """One packet in one process; note: one more line for the message. -> a short note when the process did not
    end normally."""
    logs = C.WORK / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    tag = f"{stage}-{ids[0]}" + (f"-{ids[-1]}" if len(ids) > 1 else "") + time.strftime("-%Y%m%d-%H%M%S") + \
        f"-{os.getpid()}-{next(_seq)}"
    pf = logs / f"{s['role']}.prompt.md"
    tmp = logs / f"{tag}.prompt.tmp"
    tmp.write_text(prompt(s["role"], "agentic", C.WS), encoding="utf-8")
    tmp.replace(pf)
    argv, stdin = command(s, pf, message(stage, ids, note), logs / f"{tag}.last.md")
    out = logs / f"{tag}.log"
    e = dict(os.environ, **env())
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
        e.pop(k, None)
    if s["command"] == "claude" and not s.get("advisor"):
        # the advisor is a server-side tool on a second model; a role runs on the model its profile names
        e["CLAUDE_CODE_DISABLE_ADVISOR_TOOL"] = "1"
    t0, outcome = time.time(), ""
    with open(out, "wb") as f:
        try:
            p = subprocess.Popen(argv, cwd=str(C.WS), env=e, stdout=f, stderr=subprocess.STDOUT,
                                 stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                 start_new_session=True)
        except OSError as e:
            outcome = f"not started: {e}"
        else:
            with _procs_lock:
                PROCS.add(p)
            try:
                p.communicate(stdin.encode("utf-8") if stdin is not None else None, timeout=s["timeout_minutes"] * 60)
                outcome = f"exit {p.returncode}"
            except subprocess.TimeoutExpired:
                _kill(p)
                outcome = f"timeout after {s['timeout_minutes']:g} min"
            finally:
                with _procs_lock:
                    PROCS.discard(p)
    tin, tout, session, final, models = usage(out)
    last = logs / f"{tag}.last.md"
    final = last.read_text(encoding="utf-8", errors="replace") if last.exists() else final
    count_integrity(integrity(final))
    extra = {k: v for k, v in (("session", session), ("served_by", models)) if v}
    log(stage=stage, role=s["role"], backend="cli", provider=s["provider"], model=s["model"], effort=s["effort"],
        ids=list(ids), seconds=round(time.time() - t0, 1), tokens_in=tin, tokens_out=tout, outcome=outcome,
        log=C.rel(out), final=final[-300:], **extra)
    return f"{outcome}; the agent's last words: {final.strip()[-200:] or '-'} (log: {C.rel(out)})"


def usage(path):
    """Tokens and the final message from the agent's own report: claude's JSON result, or codex's
    turn.completed events; for any other agent the last line it printed."""
    tin = tout = session = None
    lines = [x for x in path.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
    final, models = (lines[-1] if lines else ""), []
    for d in _records(lines):
        if d.get("type") == "result":
            u = d.get("usage") or {}
            tin = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            tout, session, final = u.get("output_tokens"), d.get("session_id"), str(d.get("result") or "")
            models = sorted(d.get("modelUsage") or {})
        elif d.get("type") == "turn.completed":
            u = d.get("usage") or {}
            tin = (tin or 0) + (u.get("input_tokens") or 0)
            tout = (tout or 0) + (u.get("output_tokens") or 0)
        elif d.get("type") == "thread.started":
            session = d.get("thread_id")
    return tin, tout, session, final, models


def _records(lines):
    """JSON objects from JSON lines, or from one line holding an array of them (claude --output-format json)."""
    for line in lines:
        if not line.startswith(("{", "[")):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        for x in d if isinstance(d, list) else [d]:
            if isinstance(x, dict):
                yield x


def _kill(p, grace=10):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            p.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue


def kill_all():
    with _procs_lock:
        procs = list(PROCS)
    for p in procs:
        _kill(p, grace=3)
