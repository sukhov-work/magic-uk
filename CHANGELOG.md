# Changelog

## 1.0.3 (2026-12-01)

- The code is under the MIT licence (`LICENSE`).
- `README.md` is now a short start guide: what the tool does, what to know first, install, and the steps to a first translation. Everything else moved to the new `MANUAL.md`: sources and their limits, how a run is planned, backends, packs, settings, work after a run, what was tested, timings, and the licences of what the tool uses.
- The manual gains the steps for fixing a sentence by hand.

## 1.0.2 (2026-12-01)

Found by a session that ran the default path from a work with nothing prepared.

- `cover_page` defaults to 0, no cover. With the old default a scan whose first page is text got an untranslated page as its e-book cover. The strategy step now decides the cover.
- Runbook: where a worker's transcript is when it ran in the foreground; the pilot and the eye check on a work of one unit or a few pages.
- README: the default path's row describes the run that started from `./mb new` alone and stopped for the owner's yes. The settings table lists `cover_page`.

## 1.0.1 (2026-12-01)

Corrections found by running the released version.

- A check is reported as broken only when it was waived in at least three units as well as in more than a third of them. One waiver in a one-unit work no longer counts.
- The build's title warning says when to ignore it: a work whose only top heading is a chapter heading.
- `.gitignore` covers files that tools started by a session leave in the folder (`.serena/`, `*.egg-info/`, `uv.lock`).
- `scripts/leakcheck.py --skip WORK` leaves out a work made from the engine's own test text.
- README: the tested table states what ran on the released code. A new Claude Code session took a 3-page scan to a built edition. One unit ran through all three stages on confined `claude` workers, and a whole short text on confined `codex` workers. The statement about `codex` confinement no longer claims a live refusal that was checked only with its sandbox tool.
- README and runbook: a running session loads newly rendered worker roles within a few minutes; no restart is needed.
- Runbook, contributor guide and pack guide brought in line with 1.0.0's behaviour: confined workers, `./mb profile`, `redo --keep`, `WAIT`, images copied by `./mb new`, the base-language fallback for packs.

## 1.0.0 (2026-12-01)

The first public release. The engine grew out of one run, a 228-page scanned book translated from English to Ukrainian, and now takes any work, any language pair and three kinds of worker.

**Works and profiles**

- One folder per work under `works/`: `./mb new`, `./mb use`, `./mb works`; any command takes `-w NAME`, or `MB_WORK` with a name or a path.
- One flat `profile.yaml` per work; every key has a default in `DEFAULTS` (`mbk/common.py`), and only `source_lang` and `target_lang` are required.
- `./mb new … --domain PACK` and `./mb seed [--force]` seed the work's glossary from the domain packs' glossaries for the language pair.
- `MB_WORKS` keeps the works in another folder.
- `./mb profile` prints every resolved setting and names a value of the wrong shape in one line. A profile that is not valid YAML stops a command with one line, and `./mb new` writes file names and language codes so that they stay valid.
- `./mb new --from FILE` copies the local images a Markdown or HTML file refers to.
- `typography` in the profile overrides the language pack for one work.

**Sources**

- Scanned PDF: rendering, straightening, spread splitting, an Apple Vision OCR witness in the languages of `ocr_languages`, figure candidates from DocLayout-YOLO or a built-in detector.
- PDF with a text layer: simple pages are written from the layer and done; the rest go to workers with the layer as witness. `transcribe: auto | on | off`; the choice per page is in `work/pages.tsv`.
- EPUB, DOCX, ODT, RTF, HTML, Markdown and plain text through pandoc: pages cut at headings, images copied to `figures/`, done at ingest.
- A folder of Markdown files (`content: docs`), translated file by file and written back as `build/tree/`, with its other files and linked images copied unchanged.
- `./mb init --pages=A-B` reads part of a PDF, for a sample run.

**Planning**

- `./mb probe`: a sample of at most eight pages, without a model, gives the type, text layer, OCR confidence, layout, language, size, a time estimate from the measured rates, recommended settings and a contact sheet.
- The orchestrator writes `state/strategy.md` and `state/layout_notes.md` before ingest; `human_gates` lists where it stops for the owner (`strategy`, `pilot`, `glossary`). The default is `[strategy]`, and `./mb status` reports `phase=strategy` until the strategy exists.
- `./mb doctor` shows whether the machine is ready: Python, packages, pandoc, Typst, fonts, Apple Vision, the figure detector, the agent commands and the API keys.

**Workers and backends**

- Four roles (transcriber, translator, editor, reviewer), each on its own backend.
- `claude-code`: a Claude Code session starts one subagent per line of `./mb next`.
- `cli`: one headless agent process per packet, with presets for `claude` and `codex` and any other agent as a command list.
- `api`: the engine sends the request, writes the files, runs the check and sends errors back, up to `repair_rounds` times. Providers: `anthropic`, `openai`, `google`, `openai-compatible`, and `fake` for tests. Model ids of other vendors come only from the profile.
- `./mb run STAGE [--n N] [--limit K]` runs a stage on `cli` or `api`; it can be stopped and started again. `--ids ID … [--note TEXT]` runs exactly the named items, with one more line such as `Repair: …` for the worker.
- `./mb backends` shows each role's worker and whether it can run, without calling a model. Calls and tokens go to `state/run_log.jsonl`.
- A headless worker starts in its work's folder, may write only there, and may run the engine only for that work.
- A role runs on the model its profile names: Claude Code's advisor is off for workers unless a role sets `advisor: true`.

**Prompts**

- `./mb agents` renders each role's instructions for the work from the role template, the content-integrity section, the language pack, the domain packs and the work's layout notes, and installs them in `.claude/agents/`.
- `./mb agents --print ROLE [--mode api]` shows one without writing.

**Run control**

- Per-item markers and expiring claims; a stage does not take a unit while another stage holds it, and `./mb run` keeps the claims of running items alive.
- Stages wait for each other: review follows editing when the editor pass runs, and `./mb next` prints `WAIT` with the reason when a stage has nothing to offer yet.
- A translation belongs to its source text. A re-merge or a re-ingest that changes what an id means moves the old file to a `stale/` folder; nothing a model or a person wrote is deleted.
- `./mb redo` sets a unit's translation aside so it is translated afresh; `--keep` reopens it for a repair. It refuses a page an adapter wrote from the source's own text, which has no image for a transcriber.
- Unit and page ids grow past `u999` and `p9999`.
- A transcriber marks a figure it could not frame well with `flag=<reason>` on its figure line; the report lists it.
- `./mb status`: the clock, progress, phase, editor GO or SKIP, and the next command.
- `./mb log TEXT` keeps the decision log; `./mb log --count NAME N` keeps counters such as `integrity`.
- `./mb report` writes `build/REPORT.md` with every flag raised, the counters, the models and the decision log.

**Merge and checks**

- Merge interleaves numbered steps laid across facing pages (`layout: {steps_across_spread: …}`), joins paragraphs across page breaks, writes a step-order report, and cuts units at headings and at file boundaries.
- A check registry: each check declares a code, a severity, what it needs and its kind. Built in: segment ids, empty segments, figures, untranslated text, footnotes, leftover markers, length ratio, protected code, links, placeholders and front matter, numbers, figure references, source-script words, quotes, dashes, glossary terms, first use of a coinage, forbidden patterns.
- Waivers per segment; a check waived in at least three units and in more than a third of them is reported as broken. The checks that prove nothing was dropped cannot be waived, and the report lists every waiver.
- Numbers compare as whole tokens: `15` in the source is not satisfied by `150` in the target.
- A repeated segment id fails the structure check.
- A title row written with capitals matches only that form. `./mb freeze` warns when the work's title is not a glossary row; `./mb build` warns when a work with one top heading shows another title.
- Terms match in any inflection: the language pack's word forms, else a general lemmatizer, else stems. Hyphenated, spaced and joined spellings count as one term.

**Languages and subjects**

- Language packs in `packs/lang/`: Ukrainian (`uk`) and `_generic` for any other target language. A regional code falls back to its base language's pack.
- Domain packs in `packs/domain/`: card magic, with 172 English-Ukrainian glossary rows, card-notation checks and its own style rules for Ukrainian (`STYLE.uk.md`).

**Build**

- One Markdown file feeds every format: PDF through Typst, EPUB, FB2 (also zipped), DOCX and HTML through pandoc, and Markdown.
- The build takes a unit only when its marker says it passed its check; a failing unit stops the build, or with `--allow-missing` goes in from the source and is listed.
- The contents title is localised from the document language when no pack names one.
- `./mb verify`, run by every build, opens each output, reads its text back and checks its script.
- `./mb peek input|build A-B` draws up to six pages on one sheet for an eye check.

**Tests and tools**

- 198 tests in `tests/`; `./mb selftest` pushes a synthetic scan (English to Ukrainian, both packs) and a Markdown file (English to German, no pack) through every script.
- `scripts/leakcheck.py` proves no text of any work is in the tracked files.
- A CI workflow for macOS and Ubuntu.
