"""api backend: the engine runs the worker's loop. One request carries the role prompt and what the worker would
have read; the files come back in <<<FILE id>>> blocks; the engine writes them, runs the stage's check in a
subprocess and sends the errors back in a new request, up to repair_rounds times. Every request is a single user
turn, so no vendor has to accept a replayed assistant turn. A block cut off by the output limit is never written.
A WAIVE line in a unit's notes is taken only for an error a repair has already failed to fix, and never for
structure (checks.NO_WAIVER); the next repair request says which were refused."""
import os, re, subprocess, sys
from .. import common as C
from ..checks import NO_WAIVER
from . import count_integrity, done, integrity, log, prompt
from . import providers as P

BLOCK = re.compile(r"<<<(FILE|NOTES) (\S+?)>>>[ \t]*\n?((?:(?!<<<(?:FILE|NOTES) ).)*?)<<<END>>>", re.S)
ISSUE = re.compile(r"^ERROR\s+(\S+)\s+(\S+)", re.M)
FLAG = {"translate": [], "edit": ["--edited"], "review": ["--reviewed"]}
UNIT_FORM = """Answer with one pair of blocks per unit, in this exact form and nothing else:
<<<FILE {eg}>>>
...the complete unit file, every segment line kept in order...
<<<END>>>
<<<NOTES {eg}>>>
...zero or more note lines...
<<<END>>>"""
PAGE_FORM = """Answer with one FILE block per page, in this exact form and nothing else; pages have no notes block:
<<<FILE {eg}>>>
...the complete page file, starting with its <!-- page ... --> line...
<<<END>>>"""
NOT_SENT = ("model", "effort", "max_tokens", "role", "backend", "command")


def run(stage, ids, s, note=""):
    """One packet; note: the orchestrator's line, stated before the material in every request of the packet.
    -> a short note when something did not finish; the markers decide what is done."""
    seen = []
    try:
        return _pages(ids, s, seen, note) if stage == "transcribe" else _units(stage, ids, s, seen, note)
    except P.Failed as e:
        return f"{s['provider']}: {e}"
    finally:
        count_integrity(max(seen, default=0))


def parse(text, want):
    """-> ({id: file text}, {id: notes}) for the complete blocks of the wanted ids."""
    files, notes = {}, {}
    for kind, i, body in BLOCK.findall(text):
        if i in want:
            (files if kind == "FILE" else notes)[i] = _unfence(body)
    return {i: t for i, t in files.items() if t.strip()}, notes


def _unfence(t):
    lines = t.strip("\n").split("\n")
    if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
        lines = lines[1:-1]
    return "\n".join(lines).rstrip() + "\n"


def _call(stage, s, system, text, images, ids, seen):
    def on_call(outcome, seconds, reply):
        served = getattr(reply, "served", "")
        log(stage=stage, role=s["role"], backend="api", provider=s["provider"], model=s["model"], effort=s["effort"],
            ids=list(ids), seconds=round(seconds, 1), tokens_in=getattr(reply, "tokens_in", None),
            tokens_out=getattr(reply, "tokens_out", None), outcome=outcome, **({"served_by": [served]} if served else {}))
    kw = {k: v for k, v in s.items() if k not in NOT_SENT}
    r = P.complete(system, [{"role": "user", "content": text}], images, s["model"], s["effort"], s["max_tokens"],
                   on_call=on_call, **kw)
    seen.append(integrity(r.rsplit("<<<END>>>", 1)[-1]))
    return r


def _mb(*args):
    env = dict(os.environ, MB_WORK=str(C.WS))
    r = subprocess.run([sys.executable, "-m", "mbk", *args], cwd=str(C.ENGINE), env=env, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def _read(path):
    return path.read_text(encoding="utf-8").rstrip("\n") if path.exists() else ""


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _append(path, lines):
    """Adds the lines the file does not have yet."""
    have = set(path.read_text(encoding="utf-8").splitlines()) if path.exists() else set()
    new = [x for x in dict.fromkeys(lines) if x not in have]
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(new) + "\n")


def _notes(u, text, allowed):
    """Note lines go to out/notes; WAIVE lines go to the unit's .waive file when the error is in allowed and its
    code may be waived. -> (waivers refused before a repair failed, codes refused because they are never waived)."""
    lines = [x.rstrip() for x in text.splitlines() if x.strip()]
    waive = [x.split("\t") for x in lines if x.startswith("WAIVE\t")]
    never = sorted({w[1] for w in waive if len(w) > 1 and w[1] in NO_WAIVER})
    rest = [w for w in waive if not (len(w) > 1 and w[1] in NO_WAIVER)]
    ok = ["\t".join(w[1:4]) for w in rest if len(w) >= 4 and (w[1], w[2]) in allowed]
    _append(C.NOTES / f"{u}.md", [x for x in lines if not x.startswith("WAIVE\t")])
    _append(C.OUT / f"{u}.waive", ok)
    return len(rest) - len(ok), never


def _units(stage, ids, s, seen, note=""):
    system = prompt(s["role"], "api")
    briefs = {u: _mb("brief", u, *(["--target-only"] if stage == "edit" else [])) for u in ids}
    style = _read(C.lang_pack() / "STYLE_GUIDE.md")
    rounds = int(C.cfg()["repair_rounds"])
    todo, errors, refused, repairs, cuts = list(ids), {}, {}, 0, 0
    stuck = {u: set() for u in ids}
    if stage == "translate" and not note:
        for u in [u for u in ids if (C.OUT / f"{u}.md").exists()]:
            out = _mb("check-unit", u)
            if not done(stage, u):
                errors[u] = out
        todo = [u for u in ids if not done(stage, u)]
    while todo:
        sent = set(errors)
        r = _call(stage, s, system, _unit_text(stage, todo, briefs, style, errors, refused, note), [], todo, seen)
        files, notes = parse(r, todo)
        errors, refused = {}, {}
        for u, t in files.items():
            _write(C.OUT / f"{u}.md", t)
            refused[u] = _notes(u, notes.get(u, ""), stuck[u])
            out = _mb("check-unit", u, *FLAG[stage])
            if not done(stage, u):
                errors[u] = out
                if u in sent:
                    stuck[u] |= set(ISSUE.findall(out))
        todo = [u for u in todo if not done(stage, u)]
        repairs += bool(errors)
        cuts += any(u not in files for u in todo)
        if repairs > rounds or cuts > 2:
            break
    return f"not done after the repair rounds: {' '.join(todo)}" if todo else ""


def _unit_text(stage, ids, briefs, style, errors, refused, note=""):
    L = ["Units: " + " ".join(ids), ""] + ([note, ""] if note else [])
    if style:
        L += ["===== STYLE GUIDE (binding) =====", style, ""]
    for u in ids:
        L += [f"===== {u} =====", briefs[u], ""]
        if stage in ("translate", "review"):
            L += [f"<<<SOURCE {u}>>>", _read(C.SRC / f"{u}.md"), "<<<END>>>"]
        if stage in ("edit", "review") or u in errors or (note and (C.OUT / f"{u}.md").exists()):
            L += [f"<<<TARGET {u}>>>", _read(C.OUT / f"{u}.md"), "<<<END>>>"]
        if stage == "review" and _read(C.NOTES / f"{u}.md"):
            L += [f"Notes so far for {u}:", f"<<<NOTES-SO-FAR {u}>>>", _read(C.NOTES / f"{u}.md"), "<<<END>>>"]
        if u in errors:
            L += [f"Repair: the file in TARGET {u} failed the check below. Fix every ERROR and send the corrected "
                  "complete file."]
            early, never = refused.get(u) or (0, [])
            if never:
                L.append(f"Your waiver for {', '.join(never)} was refused: segments, figures and markers must match "
                         "the source, and such an error is never waived; fix it.")
            if early:
                L.append("A waiver is taken only for an error that a repair has already failed to fix; fix these.")
            L += [f"<<<CHECK {u}>>>", errors[u], "<<<END>>>"]
        L.append("")
    L.append(UNIT_FORM.format(eg=ids[0]))
    return "\n".join(L)


def _views(p, mode):
    names = [f"{p}_a.jpg", f"{p}_b.jpg"] if mode == "tiles" else [f"{p}.jpg"]
    return [C.VIEW / n for n in names if (C.VIEW / n).exists()]


def _pages(ids, s, seen, note=""):
    system = prompt(s["role"], "api")
    mode = str(C.cfg()["view_mode"])
    rounds = int(C.cfg()["repair_rounds"])
    todo, bad, errors, repairs, cuts, looked = list(ids), [], "", 0, 0, False
    while todo:
        text, images = _page_text(todo, mode, bad, errors, note=note)
        r = _call("transcribe", s, system, text, images, todo, seen)
        files, _ = parse(r, todo)
        for p, t in files.items():
            _write(C.TRX / f"{p}.md", t)
        out = _mb("check-page", *files) if files else ""
        bad = [p for p in files if not done("transcribe", p)]
        warned = [p for p in files if p not in bad and re.search(rf"^WARN\b.*\b{p}\b", out, re.M)]
        if warned and not looked:
            looked = True
            _look(warned, out, s, system, mode, seen, note)
        errors = out if bad else ""
        todo = [p for p in todo if not done("transcribe", p)]
        repairs += bool(bad)
        cuts += any(p not in files for p in todo)
        if repairs > rounds or cuts > 2:
            break
    return f"not done after the repair rounds: {' '.join(todo)}" if todo else ""


def _page_text(ids, mode, bad, errors, look="", note=""):
    L = ["Pages: " + " ".join(ids), f"View mode: {mode}.", ""] + ([note, ""] if note else [])
    images = []
    for p in ids:
        v = _views(p, mode)
        images += v
        L += [f"===== {p} ===== images: " + (", ".join(x.name for x in v) or "none"),
              f"<<<WITNESS {p}>>>", _read(C.OCR / f"{p}.txt") or "(no witness for this page)", "<<<END>>>"]
        if p in bad or look:
            L += [f"<<<CURRENT {p}>>>", _read(C.TRX / f"{p}.md"), "<<<END>>>"]
        L.append("")
    if errors:
        L += ["Repair: the files in CURRENT failed check-page. Fix every ERROR it lists and send each page complete.",
              "<<<CHECK>>>", errors, "<<<END>>>", ""]
    if look:
        L += [look, ""]
    L += ["The images are attached in the order listed above" + (", then the contact sheets." if look else "."),
          PAGE_FORM.format(eg=ids[0])]
    return "\n".join(L), images


def _look(pages, out, s, system, mode, seen, note=""):
    """Warnings go back once, with the contact sheet of figure crops; a page that then fails keeps its earlier file."""
    sheets = [C.ENGINE / m for m in re.findall(r"^LOOK\b.*?(\S+\.jpg)", out, re.M)]
    look = ("Second look: check-page passed these pages with the warnings below. Look at the page images and the "
            "contact sheet of figure crops, correct each page where the warning is right, and send every listed page "
            "back complete (unchanged if it is right).\n<<<CHECK>>>\n" + out + "\n<<<END>>>")
    text, images = _page_text(pages, mode, [], "", look, note)
    keep = {p: _read(C.TRX / f"{p}.md") for p in pages}
    try:
        r = _call("transcribe", s, system, text, images + [x for x in sheets if x.exists()], pages, seen)
    except P.Failed:
        return
    files, _ = parse(r, pages)
    changed = [p for p, t in files.items() if t.rstrip("\n") != keep[p]]
    for p in changed:
        _write(C.TRX / f"{p}.md", files[p])
    if changed:
        _mb("check-page", *changed)
    worse = [p for p in changed if not done("transcribe", p)]
    for p in worse:
        _write(C.TRX / f"{p}.md", keep[p] + "\n")
    if worse:
        _mb("check-page", *worse)
