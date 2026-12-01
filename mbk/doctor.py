"""doctor: whether this machine is ready for ./mb, on one screen. Each line is ok, missing, optional or invalid,
with what to do. Needs no work, calls no model, and names provider keys and accounts without printing their values.
When a work is selected, its profile is checked as ./mb profile checks it. Exits non-zero only when something
required is missing or the selected work's profile is invalid."""
import importlib, json, os, pathlib, platform, re, shutil, subprocess, sys, tempfile
from importlib.metadata import version
from . import common as C

MODULE = {"opencv-python-headless": "cv2", "pillow": "PIL", "pyyaml": "yaml", "pypandoc_binary": "pypandoc"}
SETUP = "run bash setup.sh"
LOGIN = {"claude": (["auth", "status", "--json"], "claude auth login"), "codex": (["login", "status"], "codex login")}


def _line(state, what, note):
    print(f"{state:<9}{what:<24}{note}")
    return state in ("missing", "invalid")


def _floor():
    """The oldest Python pyproject.toml accepts, as (3, 9)."""
    m = re.search(r'requires-python\s*=\s*">=\s*(\d+)\.(\d+)', (C.ENGINE / "pyproject.toml").read_text(encoding="utf-8"))
    return (int(m.group(1)), int(m.group(2))) if m else (3, 9)


def _python():
    floor = _floor()
    ok = sys.version_info[:2] >= floor
    need = f"pyproject.toml asks for {floor[0]}.{floor[1]} or newer"
    return _line("ok" if ok else "missing", "python", f"{platform.python_version()} ({need})" if ok else
                 f"{platform.python_version()}: {need}; install it, then {SETUP}")


def _requirements():
    """(distribution, module) of each line of requirements.txt; a line with a platform marker is left to its own check."""
    out = []
    for line in (C.ENGINE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line and ";" not in line:
            dist = re.match(r"[A-Za-z0-9_.-]+", line).group(0).lower()
            out.append((dist, MODULE.get(dist, dist.replace("-", "_"))))
    return out


def _packages():
    bad = False
    for dist, mod in _requirements():
        try:
            importlib.import_module(mod)
        except Exception as e:
            bad |= _line("missing", dist, f"cannot import {mod} ({type(e).__name__}); {SETUP}")
            continue
        try:
            _line("ok", dist, version(dist))
        except Exception:
            _line("ok", dist, f"{mod} imports")
    return bad


def _tools():
    bad = False
    try:
        import pypandoc
        bad |= _line("ok", "pandoc", f"{pypandoc.get_pandoc_version()} from pypandoc_binary")
    except Exception as e:
        bad |= _line("missing", "pandoc", f"pypandoc cannot run it ({type(e).__name__}); {SETUP}")
    try:
        import typst
        with tempfile.TemporaryDirectory(prefix="mb_doctor_") as tmp:
            f = pathlib.Path(tmp) / "t.typ"
            f.write_text("ok", encoding="utf-8")
            typst.compile(str(f), font_paths=[str(C.FONTS)])
        bad |= _line("ok", "typst compile", "a test page compiled")
    except Exception as e:
        bad |= _line("missing", "typst compile", f"cannot compile a test page ({type(e).__name__}); {SETUP}")
    return bad


def _fonts():
    """Each family a language pack names: in fonts/, else required when the generic pack names it."""
    try:
        import yaml
    except ImportError:
        return _line("missing", "fonts", f"PyYAML is needed to read the packs' typography.yaml; {SETUP}")
    have = {f.stem.split("-")[0].lower() for f in C.FONTS.glob("*.[ot]tf")}
    named = {}
    for t in sorted((C.PACKS / "lang").glob("*/typography.yaml")):
        for fam in (yaml.safe_load(t.read_text(encoding="utf-8")) or {}).get("fonts") or []:
            named.setdefault(str(fam), []).append(t.parent.name)
    bad = False
    for fam, packs in sorted(named.items()):
        if fam.replace(" ", "").lower() in have:
            bad |= _line("ok", f"font {fam}", "in fonts/")
        elif "_generic" in packs:
            bad |= _line("missing", f"font {fam}", "not in fonts/; restore fonts/ from the repository")
        else:
            bad |= _line("optional", f"font {fam}", f"named by packs/lang/{', '.join(packs)}, not in fonts/: Typst "
                         "takes an installed font of that name, else a fallback")
    return bad


def _optional():
    from .ocr import available
    if available():
        _line("ok", "Apple Vision OCR", "a scanned page gets an OCR witness that check-page compares it with")
    else:
        _line("optional", "Apple Vision OCR", "not here (macOS with ocrmac only): scanned pages get no witness, so "
              "check-page cannot flag dropped or invented lines; a text PDF's own layer still serves")
    try:
        from .figdetect import yolo_available
        yolo = yolo_available()
    except ImportError:
        yolo = False
    _line("ok" if yolo else "optional", "figure detector", "DocLayout-YOLO proposes figure boxes on scans" if yolo else
          "DocLayout-YOLO not installed: the built-in detector proposes figure boxes; WITH_YOLO=1 bash setup.sh adds it")


def _login(cmd, where):
    """Whether a worker command is logged in, from its own status command, which calls no model: True, False, or
    None when it cannot be told. Only the yes or no is read; the account is never printed."""
    args, _ = LOGIN[cmd]
    try:
        r = subprocess.run([where, *args], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        if cmd == "claude":
            return bool(json.loads(r.stdout or "{}").get("loggedIn"))
        return r.returncode == 0
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return None


def _workers():
    from .backends import KEYS, PRESETS
    for cmd, provider in PRESETS.items():
        where = shutil.which(cmd)
        use = "the claude-code backend and backend: cli" if cmd == "claude" else "backend: cli with command: codex"
        if not where:
            _line("optional", f"{cmd} command", f"not on PATH; needed only for {use}")
            continue
        login = _login(cmd, where)
        state = {True: "logged in", False: f"not logged in: run {LOGIN[cmd][1]}", None: "login state unknown"}[login]
        _line("optional" if login is False else "ok", f"{cmd} command", f"{where}, {state}; for {use}")
    for provider, names in KEYS.items():
        if not names:
            continue
        found = next((k for k in names if (os.environ.get(k) or "").strip()), "")
        _line("ok" if found else "optional", f"{provider} key", f"{found} is set; for backend: api, provider: {provider}"
              if found else f"{' or '.join(names)} not set; needed only for backend: api, provider: {provider}")


def _profile():
    """The selected work's profile, checked as ./mb profile checks it; no line when no work is selected."""
    f = C.WS / "profile.yaml"
    if not (C.HAVE_WS and f.exists()):
        return False
    bad = C.problems()
    if not bad:
        return _line("ok", "profile", f"{C.rel(f)}: every value has the shape it needs")
    for p in bad:
        _line("invalid", "profile", p)
    return True


def main(argv):
    from . import __version__
    print(f"DOCTOR mb {__version__} on {platform.system()} {platform.machine()}")
    bad = _python()
    bad |= _packages()
    bad |= _tools()
    bad |= _fonts()
    _optional()
    _workers()
    bad |= _profile()
    if bad:
        print("DOCTOR FAIL: something required is missing or wrong; see the lines marked missing or invalid")
        sys.exit(1)
    print("DOCTOR OK: everything required is here; lines marked optional only limit what a run can use")
