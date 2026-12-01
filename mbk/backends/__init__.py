"""Role settings, the run log and ./mb backends: which worker runs each stage, and whether it can run now.
A role is set in profile.yaml under roles.<role>; what it leaves out comes from the profile's backend and the
defaults below. Model ids of vendors other than Anthropic are never filled in: the profile states them."""
import functools, json, os, re, shutil, subprocess, sys, threading, time
from .. import common as C

STAGES = ("transcribe", "translate", "edit", "review")
ROLE = dict(zip(STAGES, ("transcriber", "translator", "editor", "reviewer")))
ANTHROPIC = {"transcriber": "claude-opus-5-5", "translator": "claude-opus-5-5", "editor": "claude-opus-5-5",
             "reviewer": "claude-fable-5-2"}
SESSION = {"transcriber": ("claude-opus-5-5", "xhigh"), "translator": ("claude-opus-5-5", "xhigh"),
           "editor": ("claude-opus-5-5", "xhigh"), "reviewer": ("fable", "xhigh")}  # as the agent front matter names them
KEYS = {"anthropic": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",),
        "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "openai-compatible": (), "fake": ()}
PRESETS = {"claude": "anthropic", "codex": "openai"}
_log_lock = threading.Lock()


def resolve(role, cf):
    """One role's settings from a profile dict: backend, provider, model, effort, command and limits."""
    r = dict((cf.get("roles") or {}).get(role) or {})
    backend = str(r.get("backend") or cf.get("backend") or "claude-code")
    command = r.get("command") or ""
    if backend == "cli" and not command:
        command = {v: k for k, v in PRESETS.items()}.get(r.get("provider") or "anthropic", "")
    provider = r.get("provider") or ""
    if not provider:
        provider = PRESETS.get(command, "") if isinstance(command, str) else ""
        provider = provider or ("" if backend == "cli" else "anthropic")
    if backend == "claude-code":
        model, effort = r.get("model") or SESSION[role][0], r.get("effort") or SESSION[role][1]
    else:
        model = r.get("model") or (ANTHROPIC[role] if provider == "anthropic" else "")
        effort = r.get("effort") or ("xhigh" if provider == "anthropic" else "")
    s = {"role": role, "backend": backend, "provider": provider, "model": str(model), "effort": str(effort),
         "command": command, "base_url": str(r.get("base_url") or ""), "api_key_env": str(r.get("api_key_env") or ""),
         "max_tokens": int(r.get("max_tokens") or cf.get("max_tokens") or 64000),
         "timeout_minutes": float(r.get("timeout_minutes") or cf.get("timeout_minutes") or 30)}
    for k, v in r.items():
        s.setdefault(k, v)
    return s


def role(name):
    return resolve(name, C.cfg())


def key_names(s):
    return (s["api_key_env"],) if s.get("api_key_env") else KEYS.get(s["provider"], ())


def usable(s):
    """-> (ok, why), without calling any model: the command is on PATH, or the key is in the environment."""
    b, p = s["backend"], s["provider"]
    if b == "claude-code":
        return True, "a Claude Code session delegates one subagent per line of ./mb next"
    if b == "cli":
        cmd = s["command"]
        if isinstance(cmd, str) and cmd not in PRESETS:
            return False, f"command '{cmd}' is not a preset (claude, codex); give a list for any other agent"
        if isinstance(cmd, str) and not s["model"]:
            return False, f"set roles.{s['role']}.model in profile.yaml; the engine never guesses model ids for {p}"
        exe = cmd if isinstance(cmd, str) else str(cmd[0]) if cmd else ""
        found = shutil.which(exe) if exe else None
        return bool(found), f"{exe} {'found at ' + found if found else 'not found on PATH'}"
    if b == "api":
        from . import providers
        if p not in providers.DRIVERS:
            return False, f"unknown provider '{p}' ({', '.join(providers.DRIVERS)})"
        if p == "fake":
            return True, "answers from a script, offline"
        if not s["model"]:
            return False, f"set roles.{s['role']}.model in profile.yaml; the engine never guesses model ids for {p}"
        if p == "openai-compatible" and not s["base_url"]:
            return False, f"set roles.{s['role']}.base_url in profile.yaml"
        names = key_names(s)
        found = next((k for k in names if os.environ.get(k)), "")
        if not names:
            return True, f"{s['base_url']}, no key"
        return bool(found), f"{found} is set" if found else f"no key: set {' or '.join(names)}"
    return False, f"unknown backend '{b}' (claude-code, cli, api)"


@functools.lru_cache(maxsize=None)
def prompt(role_name, mode, start=None):
    """The role's prompt for this work, rendered by mbk/agents.py; mode is 'agentic' or 'api'; start is the folder
    an agentic worker starts in, None for the engine folder."""
    try:
        from .. import agents
        return agents.prompt(role_name, mode, start) if start else agents.prompt(role_name, mode)
    except (ImportError, ValueError, OSError) as e:
        raise SystemExit(f"ERROR: the {role_name} prompt cannot be rendered: {e}")


def done(stage, item):
    """The marker's answer, never the worker's."""
    if stage == "transcribe":
        return C.is_ok(C.TRX / f"{item}.md")
    from .. import sched
    return sched._unit_state(item)[STAGES.index(stage) - 1]


def integrity(text):
    """N from the 'integrity=N' a worker adds when the data it read held instruction-like text."""
    m = re.findall(r"\bintegrity=(\d+)", text or "")
    return int(m[-1]) if m else 0


def count_integrity(n):
    """Adds N to the work's integrity counter through ./mb log --count; a missing command is tolerated."""
    if n > 0:
        subprocess.run([sys.executable, "-m", "mbk", "log", "--count", "integrity", str(n)], cwd=str(C.ENGINE),
                       env=dict(os.environ, MB_WORK=str(C.WS)), capture_output=True)


def log(**rec):
    """One JSON line per provider call or cli process in state/run_log.jsonl."""
    line = json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **rec}, ensure_ascii=False) + "\n"
    C.STATE.mkdir(parents=True, exist_ok=True)
    with _log_lock:
        with open(C.STATE / "run_log.jsonl", "a", encoding="utf-8") as f:
            f.write(line)


def main(argv):
    """./mb backends: per role, the resolved worker and whether it can run now. Calls no model."""
    for stage in STAGES:
        s = role(ROLE[stage])
        ok, why = usable(s)
        cmd = s["command"] if isinstance(s["command"], str) else "custom:" + str((s["command"] or [""])[0])
        extra = f" command={cmd}" if s["backend"] == "cli" else ""
        state = "session" if s["backend"] == "claude-code" else "yes" if ok else "no"
        print(f"{s['role']:11} {stage:10} backend={s['backend']}{extra} provider={s['provider'] or '-'} "
              f"model={s['model'] or '(unset)'} effort={s['effort'] or '-'} usable={state} ({why})")
