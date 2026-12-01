"""Shared paths, profile, state helpers. No shared mutable manifest: state lives in
per-item marker files so parallel workers never race on one JSON.

Two roots. ENGINE is this repository: code, fonts, packs. WS is the workspace of the work
in hand (works/<name>/): its input, intermediate files, glossary, decisions and output.
MB_WORKS names another folder for the works.

The profile is read once, at import, and a profile that cannot be read stops only the commands
that need it: need_workspace() and cfg() end in one line naming the file."""
import csv, hashlib, json, os, pathlib, re, shlex, sys, time

ENGINE = pathlib.Path(__file__).resolve().parents[1]
WORKS = pathlib.Path(os.environ.get("MB_WORKS") or ENGINE / "works").expanduser().resolve()
FONTS = ENGINE / "fonts"
PACKS = ENGINE / "packs"


def place(w):
    """The folder of a work named by MB_WORK or -w: a name under works/, or a path."""
    p = pathlib.Path(w).expanduser()
    return (p if p.is_absolute() or len(p.parts) > 1 else WORKS / w).resolve()


def _workspace():
    """MB_WORK names the work: a name under works/ or a path. Without it, the name in works/.current."""
    w = (os.environ.get("MB_WORK") or "").strip()
    if not w:
        cur = WORKS / ".current"
        w = cur.read_text(encoding="utf-8").strip() if cur.exists() else ""
    return place(w) if w else None


def rel(path, start=None):
    """A path as a worker types it from the folder it starts in: start, else MB_CWD (set for a headless worker,
    which starts in its workspace), else the engine folder, where ./mb runs. Relative inside it, else absolute."""
    p = pathlib.Path(path)
    try:
        return str(p.relative_to(start or os.environ.get("MB_CWD") or ENGINE))
    except ValueError:
        return str(p)


def _read_profile(ws):
    """-> (the profile without its blank keys, the one line that says why it cannot be read, or "")."""
    f = ws / "profile.yaml" if ws else None
    if not f or not f.exists():
        return {}, ""
    import yaml
    try:
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        m = getattr(e, "problem_mark", None)
        where = f" line {m.line + 1}" if m else ""
        why = getattr(e, "problem", None) or str(e).splitlines()[0]
        return {}, (f"ERROR: {rel(f)}{where} is not valid YAML ({why}); a value that holds ': ' or ' #' or starts "
                    f"with a sign such as * & ! [ {{ must be in quotes")
    except (OSError, UnicodeDecodeError) as e:
        return {}, f"ERROR: {rel(f)} cannot be read: {e}"
    if d is None:
        return {}, ""
    if not isinstance(d, dict):
        return {}, f"ERROR: {rel(f)} must hold key: value lines; it holds a {type(d).__name__}"
    return {str(k): v for k, v in d.items() if v is not None}, ""


_ws = _workspace()
HAVE_WS = _ws is not None
WS = _ws or WORKS / "_none"
_raw, _bad = _read_profile(_ws)
SRC_LANG = str(_raw.get("source_lang") or "src").lower()
TGT_LANG = str(_raw.get("target_lang") or "tgt").lower()

WORK = WS / "work"
CLEAN, VIEW, OCR, CAND, CONTACT, CLAIMS = (WORK / d for d in ("clean", "view", "ocr", "cand", "contact", "claims"))
TRX = WORK / SRC_LANG            # one structured Markdown file per page or section of the source
FIGS = WS / "figures"
SRC = WS / "src" / SRC_LANG      # translation units in the source language
OUT = WS / "out" / TGT_LANG      # the same units in the target language
NOTES = WS / "out" / "notes"
STATE = WS / "state"
BUILD = WS / "build"
INPUT = WS / "input"
GLOSSARY = WS / "glossary" / "glossary.csv"
DNT = WS / "glossary" / "dnt.txt"

DEFAULTS = {
    # ---- the work ----
    "source_lang": "",
    "target_lang": "",
    "source": "",                 # file or folder inside the workspace
    "source_type": "auto",        # auto | tree | epub | docx | odt | rtf | html | markdown | text | text-pdf | scan-pdf
    "content": "book",            # book | document | docs
    "transcribe": "auto",         # auto | on | off
    "lang_pack": "",              # folder under packs/lang; empty = the target language if it has a pack, else _generic
    "domain_packs": [],           # folders under packs/domain
    "layout": {},                 # layout traits, for example {steps_across_spread: auto}
    "number_words": {},           # numeral -> words the number check accepts in its place
    # ---- workers ----
    "backend": "claude-code",     # claude-code | cli | api
    "roles": {},                  # role -> {backend, provider, model, effort, command}
    "repair_rounds": 3,
    "max_tokens": 64000,          # output limit of one api call; a role's own max_tokens wins
    "timeout_minutes": 30,        # longest one cli process or one api call may run before it is stopped
    # ---- output ----
    "formats": ["pdf", "epub", "fb2"],
    "figure_max_height_mm": 0,    # tallest a figure may be in the PDF; 0 = 88 on A5, 125 on larger paper
    # ---- run control and scan handling ----
    "budget_minutes": 300,
    "hard_stop": False,           # the orchestrator reads it (RUNBOOK); the engine does not
    "workers": 4,
    "ocr_workers": 3,             # processes reading the OCR witness of a scan at once
    "parallel": 8,
    "pages_per_batch": 5,
    "figs_per_batch": 20,         # a transcription batch also stops at about this many figure candidates
    "words_per_packet": 2600,
    "dpi": 300,
    "max_side_px": 3600,
    "rotate": 0,
    "split_spreads": "auto",
    "view_px": 2000,
    "view_mode": "full",
    "detector": "auto",
    "ocr_engine": "auto",         # auto | vision | none: the OCR witness of a scan; a missing engine means none
    "ocr_languages": [],          # codes or Vision tags (de, pt-BR, zh-Hant); empty = the source language
    "page_max_words": 2500,       # a born-digital source is cut into pages at headings, each under this size
    "editor_pass": "auto",
    "accuracy_pass": "on",
    "human_gates": ["strategy"],
    "unit_target_words": 1500,
    "unit_max_words": 2300,
    "title": "",
    "author": "",
    "colophon": "",
    "cover_page": 0,              # for a scan: the PDF page that is the cover of the e-books; 0 = no cover
    "paper": "a5",
    "font_size_pt": 10.5,
    "typography": {},             # keys of the language pack's typography.yaml set for this work alone
}
LISTS = ("formats", "domain_packs", "human_gates", "ocr_languages")
ONOFF = ("transcribe", "split_spreads", "editor_pass", "accuracy_pass")
FORMATS = ("pdf", "epub", "fb2", "docx", "html", "md")
GATES = ("strategy", "pilot", "glossary")
FRACTIONAL = ("timeout_minutes", "budget_minutes", "figure_max_height_mm")


def need_workspace():
    """Stop with a clear message when a command needs a work and none is selected or complete."""
    if not HAVE_WS:
        sys.exit("ERROR: no work selected. Start one with ./mb new <name>, or pick one with ./mb use <name> "
                 "(or MB_WORK=<name> ./mb ...). ./mb works lists them.")
    if not (WS / "profile.yaml").exists():
        sys.exit(f"ERROR: {WS} has no profile.yaml. Create the work with ./mb new <name>.")
    cfg()
    if not (_raw.get("source_lang") and _raw.get("target_lang")):
        sys.exit(f"ERROR: {WS / 'profile.yaml'} must set source_lang and target_lang (language codes such as en, uk, de).")


def domain_names():
    """Folder names under packs/domain."""
    d = PACKS / "domain"
    return sorted(p.name for p in d.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))) if d.is_dir() else []


def _number(v, whole):
    if isinstance(v, bool):
        return None
    try:
        n = float(v) if isinstance(v, str) else v
    except ValueError:
        return None
    if not isinstance(n, (int, float)) or n != n:
        return None
    if whole:
        return int(n) if float(n).is_integer() else None
    return n


def _check(raw):
    """-> (DEFAULTS under the profile, each value in the shape of its default; one line per value that is not)."""
    c, bad = dict(DEFAULTS), []
    allowed = {"formats": FORMATS, "human_gates": GATES, "domain_packs": domain_names()}
    for k, v in raw.items():
        d, shown = DEFAULTS.get(k), json.dumps(v, ensure_ascii=False, default=str)
        if k in ("source_lang", "target_lang") and not isinstance(v, str):
            bad.append(f'{k}: {shown} is not a language code; allowed: a code in quotes, for example {k}: "no"')
            continue
        if k in ONOFF and isinstance(v, bool):
            v = "on" if v else "off"
        elif k in LISTS:
            v = [v] if isinstance(v, str) else v
            if not isinstance(v, list):
                bad.append(f"{k}: {shown} is not a list; allowed: " + (", ".join(allowed[k]) if k in allowed else
                                                                        "a list of codes such as [de, pt-BR]"))
                continue
            v = [str(x).strip().lower() if k == "formats" else str(x).strip() for x in v]
            wrong = [x for x in v if k in allowed and x not in allowed[k]]
            if wrong:
                bad.append(f"{k}: {', '.join(wrong)} not known; allowed: {', '.join(allowed[k]) or 'none'}")
                continue
        elif isinstance(d, (int, float)) and not isinstance(d, bool):
            whole = isinstance(d, int) and k not in FRACTIONAL
            n = _number(v, whole)
            if n is None:
                bad.append(f"{k}: {shown} is not a number; allowed: {'a whole number' if whole else 'a number'}")
                continue
            v = n
        elif isinstance(d, dict) and not isinstance(v, dict):
            bad.append(f"{k}: {shown} is not a map; allowed: key: value pairs, for example {{key: value}}")
            continue
        c[k] = v
    return c, bad


def problems():
    """Every way the profile is unusable, one line each: [] when it is sound."""
    if _bad:
        return [_bad[7:]]
    need = [k for k in ("source_lang", "target_lang") if _raw.get(k) in (None, "")]
    return _check(_raw)[1] + ([f"{' and '.join(need)}: required; allowed: a language code such as en, uk, de"]
                              if need else [])


_cf = None


def cfg():
    """The profile over DEFAULTS. A profile that cannot be read, or a value of the wrong shape, ends the command
    with one line; ./mb profile lists them all."""
    global _cf
    if _cf is None:
        if _bad:
            sys.exit(_bad)
        c, bad = _check(_raw)
        if bad:
            more = f" ({len(bad) - 1} more: ./mb profile lists them)" if len(bad) > 1 else ""
            sys.exit(f"ERROR: {rel(WS / 'profile.yaml')}: {bad[0]}{more}")
        _cf = c
    return dict(_cf)


def lang_codes(code):
    """A language code, then its base language when the code names a region or a script: pt-br, pt."""
    base = re.split(r"[-_]", code)[0]
    return [code] if base == code else [code, base]


def lang_file(folder, name, src=None, tgt=None):
    """folder/name for the first pair of language codes it exists for, full codes before base languages; name
    holds {src} and {tgt}, as in glossary.{src}-{tgt}.csv. None when there is none."""
    for s in lang_codes(src or SRC_LANG):
        for t in lang_codes(tgt or TGT_LANG):
            f = pathlib.Path(folder) / name.format(src=s, tgt=t)
            if f.exists():
                return f
    return None


def lang_pack():
    """Folder of the target-language pack: the profile's lang_pack, else the target language's own pack, else its
    base language's, else _generic."""
    name = str(cfg()["lang_pack"] or "").strip()
    if not name:
        name = next((c for c in lang_codes(TGT_LANG) if (PACKS / "lang" / c).is_dir()), "_generic")
    return PACKS / "lang" / name


def domain_packs():
    return [PACKS / "domain" / str(n) for n in (cfg()["domain_packs"] or [])]


def typography():
    """The generic typography.yaml, the language pack's over it, the profile's typography map over both: script,
    fonts, contents title, quotes, dash, figure-reference word."""
    import yaml
    out = {}
    for d in (PACKS / "lang" / "_generic", lang_pack()):
        f = d / "typography.yaml"
        if f.exists():
            out.update(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    out.update(cfg()["typography"])
    return out


def mb_cmd(start=None):
    """The command prefix a worker types to act on this work. From the engine folder (start None), the ./mb -w
    form .claude/settings.json allows; from any other folder, the engine's mb by its absolute path and the
    workspace by its path, each quoted for the shell."""
    if pathlib.Path(start or ENGINE) == ENGINE:
        return "./mb -w " + shlex.quote(WS.name if WS.parent == WORKS == ENGINE / "works" else str(WS))
    return " ".join(shlex.quote(str(x)) for x in (ENGINE / "mb", "-w", WS))


def blacklist_files():
    """Forbidden-pattern tables that apply to this work: the language pack's, then each domain pack's."""
    return [f for f in [lang_pack() / "blacklist.tsv"] + [lang_file(d, "blacklist.{tgt}.tsv") for d in domain_packs()]
            if f and f.exists()]


def ensure_dirs():
    for d in (CLEAN, VIEW, OCR, CAND, TRX, CONTACT, CLAIMS, FIGS, SRC, OUT, NOTES, STATE, BUILD, INPUT, GLOSSARY.parent):
        d.mkdir(parents=True, exist_ok=True)


def pid(i):
    return f"p{i:04d}"


def page_range(spec, n):
    """'8-13' or '8' -> 0-based page indexes inside a PDF of n pages."""
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", spec.strip())
    a, b = (int(m.group(1)), int(m.group(2) or m.group(1))) if m else (0, 0)
    if not 1 <= a <= b <= n:
        raise SystemExit(f"ERROR: page range '{spec}' does not fit a PDF of {n} pages (use A-B, 1-based)")
    return list(range(a - 1, b))


def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()[:16]


def jload(path, default=None):
    p = pathlib.Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def jsave(path, obj):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def pages():
    """Page ids in reading order (written once by init)."""
    return [p["id"] for p in jload(STATE / "pages.json", [])]


def units():
    return jload(STATE / "units.json", [])


def is_ok(md_path):
    """An item is done when its .ok marker matches the current file hash."""
    md = pathlib.Path(md_path)
    ok = md.with_suffix(".ok")
    if not (md.exists() and ok.exists()):
        return False
    return jload(ok, {}).get("sha") == sha(md)


def mark_ok(md_path, **extra):
    md = pathlib.Path(md_path)
    jsave(md.with_suffix(".ok"), {"sha": sha(md), "t": time.time(), **extra})


def clock():
    c = jload(STATE / "clock.json")
    if not c:
        c = {"t0": time.time()}
        jsave(STATE / "clock.json", c)
    return c


def elapsed_min():
    return (time.time() - clock()["t0"]) / 60


# ---------- unit files: <!-- s:u012.007 --> followed by one block ----------
SEG = re.compile(r"<!-- s:(\S+) -->\n(.*?)(?=\n<!-- s:|\Z)", re.S)
FIG = re.compile(r"^\[\[FIG\s+(.*?)\]\]\s*$", re.S)


def segments(path, seq=False):
    """Segment id -> block of a unit file. seq: (id, block) pairs in file order, a repeated id kept each time."""
    text = pathlib.Path(path).read_text(encoding="utf-8")
    pairs = [(k, v.strip()) for k, v in SEG.findall(text)]
    return pairs if seq else dict(pairs)


def parse_fig(block):
    """'[[FIG a | n=12 | cap=...]]' -> dict(ref=..., n=..., cap=..., file=...) or None."""
    m = FIG.match(block.strip())
    if not m:
        return None
    parts = [x.strip() for x in m.group(1).split("|")]
    d = {"ref": parts[0], "n": "-", "cap": ""}
    for x in parts[1:]:
        if "=" in x:
            k, v = x.split("=", 1)
            d[k.strip()] = v.strip()
    if d["ref"].startswith("file="):
        d["file"] = d["ref"][5:].strip()
    return d


# ---------- glossary ----------
GCOLS = ["source", "target", "alts", "forbidden", "pos", "lock", "conf", "note"]


def glossary():
    """Rows of the work's glossary. The two term columns are `source` and `target`;
    a header named by the language code (`en`, `uk`) is read the same way."""
    rows = []
    if not GLOSSARY.exists():
        return rows
    with open(GLOSSARY, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            src = r.get("source") if r.get("source") is not None else r.get(SRC_LANG)
            tgt = r.get("target") if r.get("target") is not None else r.get(TGT_LANG)
            if not (src or "").strip():
                continue
            r["source"] = [x.strip() for x in src.split("|") if x.strip()]
            r["target"] = (tgt or "").strip()
            for k in ("alts", "forbidden"):
                r[k] = [x.strip() for x in (r.get(k) or "").split("|") if x.strip()]
            r["lock"] = (r.get("lock") or "N").strip().upper()
            r["conf"] = (r.get("conf") or "med").strip().lower()
            rows.append(r)
    return rows
