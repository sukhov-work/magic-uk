"""new / use / works / seed / profile: one folder per work under works/, selected by name; the glossary seeded
from the domain packs; the profile as the engine reads it."""
import csv, json, pathlib, re, shutil, sys, urllib.parse
from . import common as C

NAME = re.compile(r"[a-z0-9][a-z0-9._-]*")
LANG = re.compile(r"[a-z]{2,3}(-[a-z0-9]{2,8})?")
MD_IMG = re.compile(r"!\[(?:[^\]\\]|\\.)*\]\(\s*(<[^>\n]*>|[^)\s]+)")
MD_REF = re.compile(r"!\[((?:[^\]\\]|\\.)*)\](?:\[([^\]]*)\])?")
MD_DEF = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*(<[^>\n]*>|\S+)", re.M)
HTML_IMG = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.I)

PROFILE = """# Profile of one work. ./mb reads it on every command; edit it freely before the run starts.
# A key left out takes its default from DEFAULTS in mbk/common.py; ./mb profile shows every value.
source_lang: {src}
target_lang: {tgt}
source: {source}
source_type: auto        # auto | tree | epub | docx | odt | rtf | html | markdown | text | text-pdf | scan-pdf
content: book            # book | document | docs (docs writes the folder of files back into build/tree/)
transcribe: auto         # auto: workers transcribe scans and text PDFs with complex layout, nothing else; on | off
lang_pack: ""            # folder under packs/lang; empty = the target language if it has a pack, else _generic
{domain}# folders under packs/domain, for example [card-magic]; then ./mb seed
# formats: [pdf, epub, fb2]   # any of pdf epub fb2 docx html md; unset, a docs tree builds only build/tree/
human_gates: [strategy]  # the owner confirms the proposed strategy before the run; [] runs unattended
backend: claude-code     # claude-code | cli | api: who runs every role
# roles:                 # one role on another backend, for example:
#   editor: {{backend: cli, command: codex, model: <model id from the vendor>, effort: high}}
editor_pass: auto        # auto: the editor runs when the budget leaves time for it; on | off
accuracy_pass: on        # the reviewer checks every unit against the source; off skips it
parallel: 8              # workers at a time
budget_minutes: 300      # time budget of the run; status plans the optional passes by it

title: ""                # title of the edition, in the target language
author: ""
colophon: ""
# typography:            # the language pack's typography, changed for this work alone, for example:
#   {{quotes: ["“", "”", "‘", "’"], dash: "—", figure_ref: "fig", toc_title: "Contents", fonts: ["PT Serif"]}}
"""


def _opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else ""


def _select(name):
    C.WORKS.mkdir(exist_ok=True)
    (C.WORKS / ".current").write_text(name + "\n", encoding="utf-8")


def _packs(names):
    """Domain pack names -> the same list; stops when one has no folder under packs/domain."""
    have = C.domain_names()
    bad = [n for n in names if n not in have]
    if bad:
        sys.exit(f"ERROR: no domain pack {', '.join(bad)} in packs/domain (there: {', '.join(have) or 'none'})")
    return names


def _seed(ws, src, tgt, packs):
    """The domain packs' glossary seeds for this language pair -> glossary/glossary.csv, under the source and
    target column names; the header row alone when no pack has one. -> what was written, in one line."""
    seeds = [f for f in (C.lang_file(C.PACKS / "domain" / n, "glossary.{src}-{tgt}.csv", src, tgt) for n in packs) if f]
    cols, rows, names = list(C.GCOLS), [], {src: "source", tgt: "target"}
    for f in seeds:
        with open(f, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                r = {names.get(k, k): v for k, v in r.items() if k is not None}
                cols += [k for k in r if k not in cols]
                rows.append(r)
    g = ws / "glossary" / "glossary.csv"
    g.parent.mkdir(parents=True, exist_ok=True)
    with open(g, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerows(rows)
    what = f"{len(rows)} rows from " + " ".join(C.rel(f) for f in seeds) if seeds else \
        f"the header row only (no domain pack has a seed for {src}-{tgt})"
    return f"{C.rel(g)}: {what}"


def new(argv):
    name = argv[0] if argv and not argv[0].startswith("--") else ""
    src, tgt, origin = _opt(argv, "--source").lower(), _opt(argv, "--target").lower(), _opt(argv, "--from")
    if not NAME.fullmatch(name) or not LANG.fullmatch(src) or not LANG.fullmatch(tgt):
        sys.exit("usage: ./mb new NAME --from PATH --source LANG --target LANG [--domain PACK,...]\n"
                 "  NAME: lower-case letters, digits, . _ -     LANG: a language code such as en, uk, de, pt-br")
    packs = _packs([x for x in _opt(argv, "--domain").replace(",", " ").split() if x])
    ws = C.WORKS / name
    if ws.exists():
        sys.exit(f"ERROR: {C.rel(ws)} already exists. Pick it with ./mb use {name}, or choose another name.")
    source, images = "", ""
    if origin:
        o = pathlib.Path(origin).expanduser()
        if not o.exists():
            sys.exit(f"ERROR: {origin} not found")
        (ws / "input").mkdir(parents=True)
        dest = ws / "input" / o.name
        shutil.copytree(o, dest) if o.is_dir() else shutil.copy2(o, dest)
        source = f"input/{o.name}"
        from .agents import EXT
        if o.is_file() and EXT.get(o.suffix.lower()) in ("markdown", "html"):
            images = _images(o, dest.parent)
    ws.mkdir(parents=True, exist_ok=True)
    q = lambda s: json.dumps(s, ensure_ascii=False)
    domain = f"domain_packs: [{', '.join(q(p) for p in packs)}]".ljust(24) + " "
    (ws / "profile.yaml").write_text(PROFILE.format(src=q(src), tgt=q(tgt), source=q(source), domain=domain),
                                     encoding="utf-8")
    seeded = _seed(ws, src, tgt, packs)
    _select(name)
    print(f"NEW WORK {name}: {C.rel(ws)}  ({src} -> {tgt}), selected")
    print(f"  profile: {C.rel(ws / 'profile.yaml')}")
    if images:
        print(f"  images: {images}")
    print(f"  glossary: {seeded}")
    print("  next: ./mb status")


def _image_refs(text):
    """Image addresses in Markdown or HTML: inline and reference images, and <img src>."""
    defs = {k.strip().lower(): v for k, v in MD_DEF.findall(text)}
    refs = MD_IMG.findall(text) + [x for m in HTML_IMG.findall(text) for x in m if x]
    refs += [defs[k] for k in ((r or a).strip().lower() for a, r in MD_REF.findall(text)) if k in defs]
    return list(dict.fromkeys(r.strip("<>").strip() for r in refs))


def _images(src, dest):
    """Local images a Markdown or HTML file references, by paths that stay inside its folder -> copied to the same
    places under dest. -> one line: how many were copied, and which were not found or point outside."""
    base, n, lost, outside = src.parent.resolve(), 0, [], []
    for url in _image_refs(src.read_text(encoding="utf-8", errors="replace")):
        if not url or re.match(r"^[a-z][a-z0-9+.-]*:|^//|^#", url, re.I):
            continue
        p = pathlib.Path(urllib.parse.unquote(url.split("#")[0].split("?")[0]))
        f = (base / p).resolve()
        if p.is_absolute() or not f.is_relative_to(base):
            outside.append(url)
        elif f.is_file():
            to = dest / f.relative_to(base)
            to.parent.mkdir(parents=True, exist_ok=True)
            if not to.exists():
                shutil.copy2(f, to)
                n += 1
        else:
            lost.append(url)
    if not (n or lost or outside):
        return ""
    return f"{n} copied into input/" + (f"; not found: {', '.join(lost)}" if lost else "") + \
        (f"; outside the source folder, not copied: {', '.join(outside)}" if outside else "")


def seed(argv):
    """./mb seed [--force]: the glossary from the seeds of the profile's domain packs."""
    if C.glossary() and "--force" not in argv:
        sys.exit(f"ERROR: {C.rel(C.GLOSSARY)} already holds terms; ./mb seed --force replaces it with the seeds")
    print("SEED " + _seed(C.WS, C.SRC_LANG, C.TGT_LANG, _packs([str(n) for n in C.cfg()["domain_packs"] or []])))


def use(argv):
    name = argv[0] if argv else ""
    if not (C.WORKS / name / "profile.yaml").exists():
        sys.exit(f"ERROR: no work named '{name}'. ./mb works lists them.")
    _select(name)
    print(f"USING {name}")


def profile(argv):
    """./mb profile: every key as the engine reads it, * where it differs from the default and ? where the engine
    does not know it; each value of the wrong shape on an ERROR line, and a non-zero exit."""
    f = C.WS / "profile.yaml"
    if not (C.HAVE_WS and f.exists()):
        C.need_workspace()
    if C._bad:
        sys.exit(C._bad)
    cf, bad = C._check(C._raw)
    wrong = {p.split(":", 1)[0] for p in bad}
    print(f"PROFILE {C.rel(f)}  (* differs from the default, ! wrong shape, ? not a profile key)")
    for k in list(C.DEFAULTS) + [k for k in C._raw if k not in C.DEFAULTS]:
        v = C._raw[k] if k in wrong else cf.get(k)
        mark = "!" if k in wrong else "?" if k not in C.DEFAULTS else "*" if v != C.DEFAULTS[k] else " "
        print(f"{mark} {k:<21}{json.dumps(v, ensure_ascii=False, default=str)}")
    bad = C.problems()
    for p in bad:
        print(f"ERROR: {p}")
    if bad:
        sys.exit(1)


def works(argv):
    cur = C.WS.name if C.HAVE_WS else ""
    names = sorted(p.parent.name for p in C.WORKS.glob("*/profile.yaml")) if C.WORKS.exists() else []
    if not names:
        print("no works yet. Start one: ./mb new NAME --from PATH --source LANG --target LANG")
    for n in names:
        print(("* " if n == cur else "  ") + n)
