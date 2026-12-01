---
reader: anyone who changes the engine, adds a pack, an adapter, a check or a backend
shape: report
version: 1.0
---

# Design: a translation engine for any work

## Summary

`mb` turns one work (a scanned or born-digital book, a document, a folder of documentation) in one language into a finished edition in another. Language models do the reading, translating, editing and verifying. Scripts do everything that can be decided mechanically: rendering, OCR, cropping, cutting into units, term and number checks, typesetting, and the bookkeeping that lets a run stop and resume.

Three ideas carry the design.

1. **Nothing about one work, one language or one subject lives in the code.** A profile describes the work, a language pack describes the target language, a domain pack describes the subject.
2. **Every stage ends in a check that can fail,** and a failed item goes back to the queue by itself. Models are never trusted to keep terms, numbers or structure by memory.
3. **A worker is anything that can follow a prompt file and write a file.** Claude Code subagents, a headless command-line agent, or a plain API call from any of three vendors do the same job under the same checks.

## Terms

| Term | Meaning |
|---|---|
| Work | One thing to translate. |
| Workspace | `works/<name>/`: the work's input, intermediate files, glossary, decisions and output. Never committed. |
| Profile | `works/<name>/profile.yaml`: languages, source, packs, passes, backend, output formats. |
| Language pack | `packs/lang/<code>/`: style guide, forbidden patterns, typography, word-form matching, prompt sections for one target language. |
| Domain pack | `packs/domain/<name>/`: glossary seeds, notation checks, prompt notes for one subject. Optional. |
| Source adapter | Code that turns one input format into pages. |
| Page | One item of the source in reading order: a book page, or a section of a born-digital text. One structured Markdown file each. |
| Witness | A second, independent reading of a page (OCR text or a PDF text layer). The transcription is compared with it; it is never the source. |
| Unit | One translation piece, cut at headings. Every block in it has a segment id. |
| Packet | The units handed to one worker in one call. |
| Stage | `transcribe`, `translate`, `edit`, `review`. |
| Role | The worker of a stage: `transcriber`, `translator`, `editor`, `reviewer`. |
| Backend | What runs a role: `claude-code`, `cli` or `api`. |
| Marker | A small file next to a page or unit holding the hash of the content it approves. Changing the content invalidates it. |
| Claim | A file that says a worker holds an item. It expires. |
| Waiver | A line that silences one check on one segment, with its reason. |
| Brief | `state/brief.md`: the work's voice, names and decisions, at most 15 lines. |
| Strategy | `state/strategy.md`: how this work will be handled, written before the run and confirmed by the owner. |

## How a work moves

```
source ──► probe ──► strategy (model proposes, owner confirms) ──► profile
  │
  │ ingest (adapter): pages, witness, figure candidates            script
  ▼
pages ──► transcribe (only when the source has no reliable text)   workers
  │         gate: compare with witness, crop figures
  ▼
glossary + brief ──► freeze                                        orchestrator
  │ merge: pages to units with segment ids                         script
  ▼
source units ──► translate   gate: per-unit checks                 workers
  ▼
target units ──► edit (target language only)                       workers
             ──► review (target against source)                    workers
  │         gate: whole-work consistency
  ▼
build: one Markdown file ──► the formats in the profile ──► open and validate each
```

State is per-item files: markers, claims, one decision log. A change to a file invalidates its marker and returns the item to the right stage. A run can be stopped anywhere and resumed with `./mb status`.

Three rules keep that state honest.

- **Stages wait for each other.** A unit is offered to a stage only when every earlier stage that will run has finished with it and no other stage holds a claim on it. `./mb next` prints `WAIT` with the reason when a stage has nothing to offer yet, and `DONE` only when the stage is finished.
- **A translation belongs to its source text, not to its id.** When a re-merge changes or removes a unit's source, or a re-ingest changes what a page id points at, the old file moves to a `stale/` folder beside it and the item is done again.
- **Nothing a model or a person wrote is deleted.** Files that no longer apply are set aside, each move in its own dated folder.

The build takes a unit only when its marker says it passed its check. A unit that exists but fails is treated as missing: the build stops and names it, or with `--allow-missing` ships it in the source language and lists it.

## Layout

```
mb, mbk/                 the engine
  adapters/              one module per source type
  backends/              claude-code hand-out, cli runner, api providers
  checks/                the check registry
  templates/             role prompt templates, the integrity section
packs/
  lang/<code>/           STYLE_GUIDE.md  blacklist.tsv  typography.yaml  lang.py (optional)  prompts/ (optional)
  lang/_generic/         what a language without a pack gets
  domain/<name>/         glossary.<src>-<tgt>.csv  checks.py  prompt_notes.md  term_heads.<src>.txt  blacklist.<tgt>.tsv (all optional)
  GLOSSARY_SCHEMA.md
fonts/
tests/
works/<name>/            ignored by git
  profile.yaml
  input/
  work/                  clean/ view/ ocr/ cand/ contact/ claims/ <source_lang>/
  src/<source_lang>/     uNNN.md, book.md
  out/<target_lang>/     uNNN.md and its markers, uNNN.waive
  out/notes/             uNNN.md
  figures/
  glossary/              glossary.csv  dnt.txt
  state/                 pages.json units.json probe.json strategy.md layout_notes.md brief.md decisions.md
                         counters.json run_log.jsonl agents/
  build/
```

The work in hand is the one named by `./mb -w NAME`, else by `MB_WORK` (a name or a path), else by `works/.current`, which `./mb use NAME` writes. `MB_WORKS` names another folder to hold the works.

## Contracts

These are the seams. A change that keeps them needs no change elsewhere.

### Profile

One flat YAML file. Every key has a default in `mbk/common.py` (`DEFAULTS`); only the two languages are required. `./mb profile` prints the resolved value of every key and names a value of the wrong shape in one line; a profile that is not valid YAML stops a command with one line, never a traceback. A language pack is looked up by the full code, then by the base language (`pt-br`, then `pt`), then `_generic`.

| Key | Values | Meaning |
|---|---|---|
| `source_lang`, `target_lang` | language codes | required |
| `source` | path inside the workspace | the file or folder to translate |
| `source_type` | `auto`, `scan-pdf`, `text-pdf`, `epub`, `docx`, `odt`, `rtf`, `html`, `markdown`, `text`, `tree` | which adapter reads it |
| `content` | `book`, `document`, `docs` | `docs` writes a tree of files back; the others build one edition |
| `transcribe` | `auto`, `on`, `off` | `auto`: workers transcribe scans and text PDFs with complex layout, nothing else |
| `lang_pack`, `domain_packs` | folder names | empty language pack = the target language's pack if it exists, else `_generic` |
| `layout` | map | layout traits, for example `steps_across_spread: auto` |
| `number_words` | map of numeral to words | renderings the number check accepts in place of a digit |
| `typography` | map | overrides the language pack's typography for this work: contents title, quotes, dash, figure-reference word, fonts |
| `editor_pass`, `accuracy_pass` | `auto`/`on`/`off` | which optional passes run |
| `human_gates` | list, default `[strategy]` | points where the orchestrator stops for the owner: `strategy`, `pilot`, `glossary`. `./mb status` shows `phase=strategy` until `state/strategy.md` exists; the engine blocks no command, the orchestrator keeps the gate |
| `backend` | `claude-code`, `cli`, `api` | default backend for every role |
| `roles` | map of role to settings | per role: `backend`, `provider`, `model`, `effort`, `command`, `base_url`, `api_key_env`, `max_tokens`, `timeout_minutes`, `advisor` |
| `formats` | list | `pdf`, `epub`, `fb2`, `docx`, `html`, `md` |
| `budget_minutes`, `parallel`, `pages_per_batch`, `words_per_packet`, … | numbers | run control |

### Page files (what every adapter writes)

`work/<source_lang>/pNNNN.md`. First line: `<!-- page pNNNN | printed N | starts_mid yes|no | ends_mid yes|no -->`. Then blocks separated by one blank line: headings `#` to `####`, paragraphs, lists, tables, `> ` sidebars, footnote definitions, and figure lines.

A figure line in a page from a scan: `[[FIG c2 | n=12 | cap=…]]`, where `c2` names a candidate box, or `box=x0,y0,x1,y1` in page percent, with an optional `mask=`. `check-page` crops it into `figures/`. A figure line in a page from a born-digital source: `[[FIG file=<name in figures/> | n=- | cap=…]]`; the adapter has already put the image in `figures/`.

`state/pages.json` lists the pages in reading order. A page is done when its marker matches its hash. An adapter that produced reliable text marks its pages done itself; those pages skip the transcribe stage.

### Unit files

`src/<source_lang>/uNNN.md` and `out/<target_lang>/uNNN.md` hold the same segment ids in the same order: `<!-- s:uNNN.KKK -->` followed by one block. Checks compare the two files segment by segment.

### Source adapters

`mbk/adapters/<type>.py` exposes `TYPES` (the `source_type` values it reads), `detect(path) -> bool` and `ingest(path, cf, force, spec)`. `ingest` writes page files, figures, `state/pages.json`, and a witness where one exists. `mbk/adapters/__init__.py` picks the adapter from `source_type`, or by asking each `detect` in order. `mbk/probe.py` describes each type and must learn a new one too.

### Worker protocol

A worker gets the role's prompt, rendered for this work, and one message. `./mb agents` writes the prompts to `state/agents/<role>.md` for reading and installs them for Claude Code; the `cli` backend renders a fresh copy into `work/logs/` for each run, and the `api` backend sends the api-mode version directly. The message holds the item ids, plus mode lines such as `View mode: tiles.` or `Repair: …`. The worker writes the item files, runs `check-page …` or `check-unit …` by the command prefix its prompt gives (`./mb -w <work>` for a subagent in the engine folder, the engine's `mb` by absolute path for a headless worker in its workspace) until the check passes, and ends with one line: `OK …` or `FAIL <id>: <reason>`. The engine trusts the marker, never the line.

### Backends

| Backend | Who runs the loop | Used for |
|---|---|---|
| `claude-code` | a Claude Code session delegates one subagent per line of `./mb next` | interactive runs, judgment-heavy works |
| `cli` | `./mb run <stage>` starts one headless agent process per packet (`claude -p`, `codex exec`, or any command in the profile) | unattended runs, any vendor's agent |
| `api` | `./mb run <stage>` calls a provider, writes the file, runs the check, sends the errors back, up to `repair_rounds` times | any model reachable over HTTP |

API providers are drivers in `DRIVERS` in `mbk/backends/providers.py`: `anthropic`, `openai`, `google`, `openai-compatible` (any base URL), and `fake` for tests. Each turns one request into the vendor's HTTP call and reads back the text, the usage and whether the reply was cut off. `complete(system, messages, images, model, effort, max_tokens)` is the shared wrapper around them, with retries and timeouts. Keys come from the environment. Model ids for other vendors are never guessed by the engine; the profile states them.

The `claude` preset of the `cli` backend sets `CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1` for its workers, so a role runs on the model its profile names and on no other; `advisor: true` on a role lifts that.

A headless worker is confined to its work. The process starts in the workspace folder and may write only there. It runs the engine by one prefix, the engine's `mb` by absolute path with `-w` and the quoted workspace path, and that prefix is the only command the `claude` preset allows; the `codex` preset's sandbox covers the workspace and not the engine. `./mb` refuses `-w` for another work when `MB_WORK` is set, and refuses `new`, `use` and `agents` from inside a worker. A worker can still read the engine, because the style guide and the packs live there.

### Prompts

`./mb agents` renders each role's prompt from these sources, in this order: the role template (`mbk/templates/<role>.md`), the content-integrity section (always present: `mbk/templates/integrity.md`, or the language pack's version of it in the role's working language, `prompts/integrity.<role>.md`), the language pack's section for the role, each domain pack's `prompt_notes.md` and, for the translator, editor and reviewer, its `STYLE.<target>.md`, and the work's own notes (`state/layout_notes.md`). It writes `state/agents/<role>.md`, and installs copies with Claude Code front matter in `.claude/agents/`, which is generated and ignored by git.

### Checks

Each check in `mbk/checks/` declares a code, a severity and what it needs: nothing, a language, or a domain pack. `check-unit` runs the checks that apply to the profile. A language pack's `lang.py` supplies word forms and its own checks; a domain pack's `checks.py` supplies notation checks. A check waived in at least three units and in more than a third of them is reported as broken, not as passed.

A waiver silences a judgment, never the structure. The checks that prove nothing was dropped (segment ids and their order, an empty segment, a figure line, a leftover marker, an untranslated segment, a missing target file) cannot be waived, in a waiver file or through the `api` backend. The report lists every waiver in force with its reason, and every waiver that was refused.

Word-form matching falls back in three steps: the language pack's `lang.py`, then a general lemmatizer if it knows the language, then stem matching. Term matching treats hyphenated, spaced and joined spellings as one.

## Decisions and their reasons

| Decision | Reason |
|---|---|
| Vision transcription by parallel workers, with OCR as witness | Local OCR alone is weak on old scans and wrong on reading order; workers scale with page count; the witness catches dropped and invented lines. |
| A frozen glossary enforced by lemma | Parallel translators cannot keep terms consistent by memory. |
| The editor never sees the source | It hears the text as a reader will. |
| The reviewer runs last and on the strongest model | It verifies the text that will be printed. |
| Per-item markers and claims, no shared manifest | Parallel workers never race on one file; any item can be redone alone. |
| The profile is flat | A reader finds a setting by searching for its name. |
| Prompts are rendered per work | A worker reads only its own prompt file; anything the work needs must be in it. |
| The engine runs the fan-out for `cli` and `api` backends | In the first full run the orchestrating session re-read more input than all workers together, one turn per freed slot. |
| Model ids of other vendors come from the profile | They change faster than this repository. |

## What the first full run measured

A 228-page scanned book, English to Ukrainian, 34,217 source words, 644 figures, 8 workers at a time.

| Phase | Finished at minute |
|---|---|
| Transcription | 61 |
| Merge, glossary freeze | 70 |
| Translation (70 units) | 102 |
| Editor pass | 122 |
| Review pass | 132 |
| Build, fixes, final build | 145 |

Rates: 3.7 pages a minute for transcription, about 1,070 source words a minute for translation. Transcription cost about as much as translation and editing together; a source with reliable text skips it.

## Verified and assumed

As of release 1.0.0, 2026-12-01, on one Apple Silicon Mac.

| Claim | Status |
|---|---|
| The engine reproduces the first full run | Verified. On a copy of that run: the merge gives the same 70 unit files byte for byte, the checks give 0 errors with no waiver added, the assembled text is byte-identical, the PDF has 556 pages. |
| Every check and script works offline | Verified: 197 tests, and `./mb selftest` with a synthetic scan and a born-digital text in a language pair without a pack. |
| A born-digital text runs end to end on headless `claude` workers | Verified live: 7,089 words, English to Ukrainian, 3 of 3 units through translate, edit and review; four formats built. That run preceded worker confinement; afterwards one unit went through all three stages again, each role on its own model. |
| The same on headless `codex` workers, into a language without a pack | Verified live on the released command lines: 1,105 words, English to German, all three stages; three formats built. |
| A headless worker cannot write outside its work | Verified live for writes into the engine and into another work on both command lines, with one gap: the `codex` setting that closes the temporary folders was checked with its sandbox tool, not in a model run. |
| A role runs only on the model its profile names | Verified live after the advisor was switched off: an Opus edit worker and the Fable reviewers each ran on their own model alone. The pilot's first translate and edit stages ran before the switch and did consult a second model. |
| The four HTTP providers work | Assumed. No key existed on the build machine; each driver is tested against a local stub that asserts the request shape from the vendor's documentation. |
| Transcription works through the `cli` and `api` backends | Assumed. Covered by tests with stand-in workers; never run live. |
| A scan runs end to end in a Claude Code session | Verified live twice on a small scale: a 3-page synthetic scan with two drawings, to PDF, EPUB and FB2 with 0 check errors. The workers' transcripts show Opus 5.5 and Fable at `xhigh`. |
| A session proposes the strategy and waits for the owner | Verified live once: from a work with nothing prepared, a new session probed the scan, wrote `state/strategy.md` and the layout notes, chose a domain pack, set the profile, rendered the roles, stopped with three questions, and went on to a built edition after a yes. About 20 minutes in all. |
| A full scanned book runs end to end on this version | Assumed. The first full run used the earlier engine; this version reproduces its results from its files but did not transcribe or translate it again. |
| A running session loads newly rendered roles | Verified twice: in one session the roles appeared several minutes after `./mb agents`, and a delegation in the first seconds failed with "Agent type not found"; in another, a session's own first delegations after its `./mb agents` found them. |
| The translations read well and are right | Assumed. Only the pipeline's own checks and reviewers say so. No person has read an edition against its source. The stricter number check of 1.0 flags one segment of the first full run for a look. |
| It runs on Linux, and on Python 3.9 to 3.12 | Assumed. Every file compiles under 3.9; tests ran on 3.13 on macOS. |

## Roadmap

| Milestone | What it needs |
|---|---|
| Linux | An OCR engine besides Apple Vision behind `ocr_engine`; the rest of the engine has no macOS call. |
| More language packs | A style guide and forbidden patterns per target language; `packs/lang/_generic` works meanwhile. |
| Re-translation after a source update | Unit markers already carry the source hash; the missing part is aligning old and new units. |
