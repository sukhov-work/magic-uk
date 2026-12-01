"""Shared fixtures. Every test works in its own throwaway workspace, never in works/."""
import os, pathlib, subprocess, sys
import pytest

ENGINE = pathlib.Path(__file__).resolve().parents[1]


def make_workspace(path, source_lang="en", target_lang="uk", **profile):
    """A workspace folder with a profile that runs unattended (human_gates: []). Extra keyword arguments become
    profile keys."""
    import yaml
    path = pathlib.Path(path)
    (path / "glossary").mkdir(parents=True, exist_ok=True)
    (path / "input").mkdir(exist_ok=True)
    data = {"source_lang": source_lang, "target_lang": target_lang, "workers": 2, "human_gates": [], **profile}
    (path / "profile.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def mb(ws, *args, expect=0, env=None):
    """Run ./mb against a workspace in a fresh process. Returns stdout + stderr. Prompts installed for Claude Code go
    to a folder beside the workspace unless MB_AGENTS_DIR names one, so ./mb next never reads the engine's own."""
    e = dict(os.environ, MB_WORK=str(ws), PYTHONUNBUFFERED="1", **(env or {}))
    e.setdefault("MB_AGENTS_DIR", str(pathlib.Path(ws).parent / "claude-agents"))
    r = subprocess.run([sys.executable, "-m", "mbk", *args], cwd=str(ENGINE), env=e, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    assert (r.returncode != 0) == (expect != 0), f"./mb {' '.join(args)} exited {r.returncode}\n{out}"
    return out


@pytest.fixture
def workspace(tmp_path):
    return make_workspace(tmp_path / "work")
