"""agents: the role prompts of the work in hand.

A role's prompt is rendered from five sources, in this order: the role template (templates/<role>.md),
the content-integrity section (templates/integrity.md, or the language pack's prompts/integrity.<role>.md),
the language pack's prompts/<role>.md (else the one in packs/lang/_generic), each domain pack's
prompt_notes.md and, for the roles that write the target language, its STYLE.<target>.md (the subject's
style rules in that language), and the work's state/layout_notes.md, which is taken as written. Templates
and pack files take {{name}} and {{#if name}} … {{else}} … {{/if}}.

Commands and paths in a prompt are the ones valid from the folder the worker starts in: the engine folder
for a Claude Code subagent, the workspace for a headless worker of the cli backend.

./mb agents writes state/agents/<role>.md and installs each prompt with Claude Code front matter in
.claude/agents/ (MB_AGENTS_DIR names another folder), with the workspace path in .work there.
./mb agents --print ROLE [--mode api] prints one."""
import json, os, pathlib, re, sys
from . import common as C
from .backends import SESSION as MODELS

ROLES = ("transcriber", "translator", "editor", "reviewer")
MODES = ("agentic", "api")
TEMPLATES = pathlib.Path(__file__).resolve().parent / "templates"
TOOLS = "Read, Write, Edit, Bash, Glob, Grep"
MAX_TURNS = 60
NOUN = {"book": "book", "document": "document", "docs": "documentation set"}
MARKUP = {"markdown", "html", "tree", "epub", "docx"}
EXT = {".pdf": "pdf", ".md": "markdown", ".markdown": "markdown", ".mdx": "markdown", ".html": "html",
       ".htm": "html", ".xhtml": "html", ".epub": "epub", ".docx": "docx", ".txt": "text"}
LANGS = {"ar": "Arabic", "be": "Belarusian", "bg": "Bulgarian", "bn": "Bengali", "ca": "Catalan", "cs": "Czech",
         "cy": "Welsh", "da": "Danish", "de": "German", "el": "Greek", "en": "English", "eo": "Esperanto",
         "es": "Spanish", "et": "Estonian", "eu": "Basque", "fa": "Persian", "fi": "Finnish", "fr": "French",
         "ga": "Irish", "gl": "Galician", "he": "Hebrew", "hi": "Hindi", "hr": "Croatian", "hu": "Hungarian",
         "hy": "Armenian", "id": "Indonesian", "is": "Icelandic", "it": "Italian", "ja": "Japanese", "ka": "Georgian",
         "kk": "Kazakh", "ko": "Korean", "la": "Latin", "lt": "Lithuanian", "lv": "Latvian", "mk": "Macedonian",
         "ms": "Malay", "nb": "Norwegian Bokmål", "nl": "Dutch", "nn": "Norwegian Nynorsk", "no": "Norwegian",
         "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sk": "Slovak", "sl": "Slovenian",
         "sq": "Albanian", "sr": "Serbian", "sv": "Swedish", "sw": "Swahili", "th": "Thai", "tr": "Turkish",
         "uk": "Ukrainian", "ur": "Urdu", "vi": "Vietnamese", "zh": "Chinese"}
DESC = {
    "transcriber": "Transcribes a batch of {src} pages of the work into structured Markdown from the page images, "
                   "with reading order, figures and captions. Use for every line printed by \"{mb} next transcribe\".",
    "translator": "Translates units of the work from {src} into native, idiomatic {tgt} under the frozen glossary "
                  "and the language rules. Use for every line printed by \"{mb} next translate\".",
    "editor": "Fresh-eyes {tgt} editor. Polishes translated units for native fluency without seeing the {src} source. "
              "Use for every line printed by \"{mb} next edit\".",
    "reviewer": "Bilingual accuracy verification of translated units against the {src} source (the run's critical "
                "verification pass). Fixes only meaning and method errors. Use for every line printed by "
                "\"{mb} next review\", and for DOUBT notes the orchestrator wants resolved.",
}
TAG = re.compile(r"\{\{\s*(#if\s+\w+|else|/if|\w+)\s*\}\}")
ALONE = re.compile(r"^[ \t]*(\{\{\s*(?:#if\s+\w+|else|/if)\s*\}\})[ \t]*\n", re.M)


def render(text, ctx, name="template"):
    """{{name}} and {{#if name}} … {{else}} … {{/if}} (nested). An unknown name or an open block is an error."""
    text = ALONE.sub(r"\1", text)
    out, stack, on, pos = [], [], True, 0
    for m in TAG.finditer(text):
        if on:
            out.append(text[pos:m.start()])
        pos = m.end()
        tag = m.group(1)
        if tag in ("else", "/if"):
            if not stack:
                raise ValueError(f"{name}: '{m.group(0)}' outside an if block")
            outer, cond = stack[-1]
            if tag == "else":
                on = outer and not cond
            else:
                stack.pop()
                on = outer
            continue
        key = tag.split()[-1]
        if key not in ctx:
            raise ValueError(f"{name}: unknown name '{key}'")
        if tag.startswith("#if"):
            stack.append((on, bool(ctx[key])))
            on = on and bool(ctx[key])
        elif on:
            out.append(str(ctx[key]))
    if stack:
        raise ValueError(f"{name}: an if block is not closed")
    out.append(text[pos:])
    s = re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()
    if "{{" in s or "}}" in s:
        raise ValueError(f"{name}: a tag the renderer does not know")
    return s


def lang_name(code):
    code = str(code).lower()
    return LANGS.get(code) or LANGS.get(re.split(r"[-_]", code)[0]) or code


def source_type(cf):
    """The profile's source_type; for auto, a guess from the source path. A bare PDF may be a scan or have text."""
    t = str(cf["source_type"] or "auto")
    if t != "auto" or not cf["source"]:
        return t
    p = C.WS / str(cf["source"])
    return "tree" if p.is_dir() else EXT.get(p.suffix.lower(), "auto")


def context(role, mode, start=None):
    """Every name a template may use: role and mode flags, the languages in words, commands, paths, source traits.
    start: the folder the worker starts in; None is the engine folder."""
    if role not in ROLES or mode not in MODES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}; mode one of {', '.join(MODES)}")
    cf = C.cfg()
    st = source_type(cf)
    sg = C.lang_pack() / "STYLE_GUIDE.md"
    text = st in ("text-pdf", "pdf", "auto")
    at = lambda p: C.rel(p, start or C.ENGINE)
    ctx = {r: r == role for r in ROLES}
    ctx.update(
        agentic=mode == "agentic", api=mode == "api", mb=C.mb_cmd(start),
        work=NOUN.get(str(cf["content"]), "book"), docs=cf["content"] == "docs",
        source_language=lang_name(C.SRC_LANG), target_language=lang_name(C.TGT_LANG),
        src_dir=at(C.SRC), out_dir=at(C.OUT), notes_dir=at(C.NOTES), trx_dir=at(C.TRX),
        view_dir=at(C.VIEW), witness_dir=at(C.OCR), brief=at(C.STATE / "brief.md"),
        style_guide=at(sg) if sg.exists() else "", blacklist=bool(C.blacklist_files()),
        illegible=C.typography().get("illegible") or "illegible",
        text_witness=text, ocr_witness=not text or st in ("pdf", "auto"),
        markup=cf["content"] == "docs" or st in MARKUP)
    return ctx


def integrity_file(role):
    """The language pack's own version of the integrity section for this role, else the template."""
    f = C.lang_pack() / "prompts" / f"integrity.{role}.md"
    return f if f.exists() else TEMPLATES / "integrity.md"


def lang_section(role):
    """-> (file or None, True when it is the _generic stand-in for a section the pack lacks)."""
    pack = C.lang_pack()
    f = pack / "prompts" / f"{role}.md"
    if pack.name != "_generic" and f.exists():
        return f, False
    g = C.PACKS / "lang" / "_generic" / "prompts" / f"{role}.md"
    return (g, True) if g.exists() else (None, False)


def domain_sections(role):
    """Each domain pack's prompt_notes.md, and its STYLE.<target>.md for a role that writes the target language."""
    out = []
    for d in C.domain_packs():
        style = None if role == "transcriber" else C.lang_file(d, "STYLE.{tgt}.md")
        out += [f for f in (d / "prompt_notes.md", style) if f and f.exists()]
    return out


def _part(f, ctx):
    return render(f.read_text(encoding="utf-8"), ctx, C.rel(f))


def prompt(role, mode="agentic", start=None):
    """The rendered prompt of a role. agentic: the worker has tools, works on the files and runs the checks.
    api: the worker has no tools, gets everything in the message and answers with file blocks.
    start: the folder an agentic worker starts in; None is the engine folder, where Claude Code runs."""
    ctx = context(role, mode, start)
    guard = _part(integrity_file(role), ctx)
    if "integrity=N" not in guard:
        raise ValueError(f"{C.rel(integrity_file(role))}: the content-integrity section must end in the integrity=N rule")
    parts = [_part(TEMPLATES / f"{role}.md", ctx), guard]
    sec = lang_section(role)[0]
    if sec:
        parts.append(_part(sec, ctx))
    parts += [_part(f, ctx) for f in domain_sections(role)]
    notes = C.STATE / "layout_notes.md"
    t = notes.read_text(encoding="utf-8").strip() if notes.exists() else ""
    if t:
        parts.append(t if t.startswith("#") else f"## This {ctx['work']}\n\n{t}")
    return "\n\n".join(p for p in parts if p) + "\n"


def model_of(role):
    r = (C.cfg()["roles"] or {}).get(role) or {}
    m, e = MODELS[role]
    return str(r.get("model") or m), str(r.get("effort") or e)


def _scalar(s):
    return json.dumps(s, ensure_ascii=False) if re.search(r": | #|^\W", s) else s


def front(role):
    model, effort = model_of(role)
    d = DESC[role].format(src=lang_name(C.SRC_LANG), tgt=lang_name(C.TGT_LANG), mb=C.mb_cmd())
    return "\n".join(["---", f"name: {role}", f"description: {_scalar(d)}", f"tools: {TOOLS}", f"model: {model}",
                      f"effort: {effort}", "permissionMode: acceptEdits", "omitClaudeMd: true",
                      f"maxTurns: {MAX_TURNS}", "---", ""])


def install_dir():
    return pathlib.Path(os.environ.get("MB_AGENTS_DIR") or C.ENGINE / ".claude" / "agents")


def main(argv):
    if "--print" in argv:
        i = argv.index("--print")
        role = argv[i + 1] if i + 1 < len(argv) else ""
        mode = argv[argv.index("--mode") + 1] if "--mode" in argv and argv.index("--mode") + 1 < len(argv) else "agentic"
        if role not in ROLES or mode not in MODES:
            sys.exit(f"usage: ./mb agents [--print ROLE [--mode agentic|api]]   roles: {' '.join(ROLES)}")
        sys.stdout.write(prompt(role, mode))
        return
    state, inst = C.STATE / "agents", install_dir()
    state.mkdir(parents=True, exist_ok=True)
    inst.mkdir(parents=True, exist_ok=True)
    texts = {r: prompt(r) for r in ROLES}
    print(f"AGENTS for {C.WS.name}: {lang_name(C.SRC_LANG)} to {lang_name(C.TGT_LANG)}, "
          f"language pack {C.lang_pack().name}, domain packs {' '.join(d.name for d in C.domain_packs()) or '-'}")
    for r in ROLES:
        (state / f"{r}.md").write_text(texts[r], encoding="utf-8")
        (inst / f"{r}.md").write_text(front(r) + "\n" + texts[r], encoding="utf-8")
        model, effort = model_of(r)
        print(f"  {r:<12} {model} effort={effort}  {C.rel(state / (r + '.md'))}")
    (inst / ".work").write_text(f"{C.WS}\n", encoding="utf-8")
    print(f"  installed in {C.rel(inst)}/, for the work in {C.rel(C.WS)}")
    generic = [r for r in ROLES if lang_section(r)[1]]
    if generic:
        why = (f"no language pack for {lang_name(C.TGT_LANG)}" if C.lang_pack().name == "_generic"
               else f"packs/lang/{C.lang_pack().name}/prompts has no section for them")
        print(f"  generic language sections from packs/lang/_generic ({why}): " + " ".join(generic))
    for d in C.domain_packs():
        if not (d / "prompt_notes.md").exists():
            print(f"  domain pack {d.name}: no prompt_notes.md")
    print("A running Claude Code session may need a restart to load new agent files; /agents in the session shows "
          "what it has.")
