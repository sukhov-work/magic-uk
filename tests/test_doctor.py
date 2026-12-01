"""./mb doctor: one screen, no work needed, key names without values, non-zero only when something required is missing
or the selected work's profile is invalid."""
import os, re, sys
from conftest import make_workspace, mb

KEY = "sk-test-not-a-real-key-41c2"


def test_doctor_reports_each_item_and_never_prints_a_key(tmp_path):
    out = mb(tmp_path / "none", "doctor", env={"ANTHROPIC_API_KEY": KEY, "OPENAI_API_KEY": "", "GEMINI_API_KEY": "",
                                               "GOOGLE_API_KEY": ""})
    lines = out.splitlines()
    assert lines[0].startswith("DOCTOR mb ") and lines[-1].startswith("DOCTOR OK")
    assert all(re.match(r"(ok|missing|optional|invalid) +\S", l) for l in lines[1:-1]), out
    for item in ("python", "pypdfium2", "typst", "pandoc", "typst compile", "font DejaVu Sans", "Apple Vision OCR",
                 "figure detector", "claude command", "codex command", "anthropic key", "openai key", "google key"):
        assert any(re.match(rf"(ok|missing|optional) +{re.escape(item)}  ", l) for l in lines), item
    assert "ANTHROPIC_API_KEY is set" in out and "OPENAI_API_KEY not set" in out and KEY not in out
    assert re.search(r"^ok +python +3\.\d+\.\d+ \(pyproject\.toml asks for 3\.9 or newer\)$", out, re.M)
    assert len(lines) <= 40


STATUS = '''#!{python}
import json, sys
if sys.argv[1:] == ["auth", "status", "--json"]:
    print(json.dumps({{"loggedIn": {claude}, "email": "someone@example.org", "orgName": "Some Org"}}))
elif sys.argv[1:] == ["login", "status"]:
    print("Logged in using ChatGPT" if {codex} else "Not logged in")
    sys.exit(0 if {codex} else 1)
else:
    sys.exit("a model call: " + " ".join(sys.argv[1:]))
'''


def test_doctor_says_whether_each_worker_command_is_logged_in(tmp_path):
    for claude, codex in ((True, False), (False, True)):
        d = tmp_path / f"bin{claude}"
        d.mkdir()
        for name in ("claude", "codex"):
            (d / name).write_text(STATUS.format(python=sys.executable, claude=claude, codex=codex))
            (d / name).chmod(0o755)
        out = mb(tmp_path / "none", "doctor", env={"PATH": str(d) + os.pathsep + os.environ["PATH"]})
        for name, on, how in (("claude", claude, "claude auth login"), ("codex", codex, "codex login")):
            state = "ok" if on else "optional"
            said = "logged in;" if on else f"not logged in: run {how};"
            assert re.search(rf"^{state} +{name} command +{re.escape(str(d / name))}, {said}", out, re.M), out
        assert "example.org" not in out and "Some Org" not in out


def test_doctor_checks_the_selected_work_profile(tmp_path):
    ws = make_workspace(tmp_path / "w", formats=["pdf", "docxx"])
    out = mb(ws, "doctor", expect=1)
    assert re.search(r"^invalid +profile +formats: docxx not known; allowed: pdf, epub", out, re.M)
    assert out.splitlines()[-1].startswith("DOCTOR FAIL")
    ok = mb(make_workspace(tmp_path / "v"), "doctor")
    assert re.search(r"^ok +profile +\S+profile\.yaml: every value has the shape it needs$", ok, re.M)


def test_doctor_fails_when_a_required_package_cannot_be_imported(tmp_path):
    d = tmp_path / "site"
    d.mkdir()
    (d / "sitecustomize.py").write_text("import sys\nsys.modules['simplemma'] = None\n")
    out = mb(tmp_path / "none", "doctor", env={"PYTHONPATH": str(d)}, expect=1)
    assert re.search(r"^missing +simplemma +cannot import simplemma", out, re.M) and "DOCTOR FAIL" in out
