# Contributing

Read `DESIGN.md` first: it states the contracts between the parts. A change that keeps them needs no change elsewhere.

## How the code is laid out

`mb` is the single entry point; it runs `python -m mbk` from `.venv/`. `mbk/__main__.py` maps each command to one module. `mbk/common.py` holds the two roots (the engine folder and the selected work's folder), the profile with every default in `DEFAULTS`, and the per-item marker files that replace a shared manifest. `mbk/workspace.py` makes and selects works, shows and checks their profile (`./mb profile`), and seeds their glossary from the domain packs. `mbk/doctor.py` checks whether the machine is ready. `mbk/probe.py` looks at a source before a run. `mbk/ingest.py` holds the image stages of a paginated source (render, straighten, split spreads, OCR witness, figure candidates, views), with `mbk/ocr.py` (Apple Vision through ocrmac) and `mbk/figdetect.py` (DocLayout-YOLO when installed, plus a classic detector). `mbk/pagecheck.py` validates a page, compares it with its witness and crops its figures. `mbk/merge.py` turns pages into translation units with segment ids. `mbk/terms.py` mines term candidates and freezes the glossary; `mbk/lang.py` matches terms and word forms in any language. `mbk/qa.py` runs the checks on units. `mbk/sched.py` is the dashboard, the work queue with its claims, the log and the report. `mbk/runner.py` runs a stage through the `cli` or `api` backend. `mbk/agents.py` renders the role prompts. `mbk/build.py` assembles one Markdown file and builds every format from it. `mbk/selftest.py` pushes a synthetic scan and a Markdown file through every script.

`mbk/adapters/` has one module per source type: `scan_pdf`, `text_pdf`, `pandoc` (EPUB, DOCX, ODT, RTF, HTML, Markdown, plain text) and `tree` (a folder of Markdown files). Each turns its input into page files and `state/pages.json`.

`mbk/backends/` decides which worker runs each role (`__init__.py`) and runs one headless agent process per packet (`cli.py`). `api.py` runs the loop of request, write, check and repair over HTTP, and `providers.py` speaks to each vendor over plain HTTPS: `anthropic`, `openai`, `google`, `openai-compatible`, and `fake` for tests.

`mbk/checks/` is the check registry and the built-in checks: structure, protected content, numbers, script and typography, glossary, forbidden patterns. `mbk/templates/` holds one prompt template per role and the content-integrity section.

`packs/` holds the language packs and the domain packs (`packs/README.md`) and the glossary rules (`packs/GLOSSARY_SCHEMA.md`). `fonts/` holds PT Serif and DejaVu Sans with their licences. `tests/` is the pytest suite; every test builds its own workspace in a temporary folder and never touches `works/`. `scripts/leakcheck.py` checks the tracked files before a push.

## Run the tests

1. Install with the test tools: `DEV=1 bash setup.sh`.
2. Run the suite and the selftest:

   ```bash
   .venv/bin/python -m pytest
   ./mb selftest
   ```

3. `./mb selftest --keep` keeps its two workspaces and prints their paths, for a look at every intermediate file.

The CI workflow (`.github/workflows/ci.yml`) runs `WITH_YOLO=0 bash setup.sh` and the suite on `ubuntu-latest` and `macos-latest` with Python 3.13.

## Add a source adapter

1. Write `mbk/adapters/<name>.py` with `TYPES` (the `source_type` values it reads), `detect(path) -> bool`, and `ingest(path, cf, force=False, spec="")`; add `kind(path)` when one module reads several types. `ingest` writes one page file per page with `page_text()` from `mbk/adapters/__init__.py`, `state/pages.json` and `work/pages.tsv`. It puts images into `figures/` as `file=` figure lines, and calls `accept(ids)` for pages whose text it trusts, which checks them and marks them done.
2. Add the module to `MODULES` in `mbk/adapters/__init__.py`. With `source_type: auto`, each `detect` is asked in that order, so a narrow detector goes before a broad one.
3. Teach `./mb probe` the type: `main()` in `mbk/probe.py` branches on it.
4. Map the file extension in `EXT` in `mbk/agents.py`, and add the type to `MARKUP` there when its markup must survive translation.
5. Add the value to the `source_type` comment in `DEFAULTS`, the profile table in `DESIGN.md`, and the source table in `README.md`.
6. Test in `tests/test_adapters.py`: make a small source inside the test, run `init`, and assert `INIT OK`, the page files, their `.ok` markers and `state/pages.json`. Add a damaged file that must give a one-line `ERROR`, never a traceback.

## Add a check

1. In a module of `mbk/checks/`, decorate a function with `@check("CODE", "ERROR", needs="", kind="seg")`. A `seg` check gets a segment `x` (`x.s` the source, `x.t` the target, `x.u` the unit); a `gate` runs first and may narrow `x.s` and `x.t` or set `x.stop`; a `unit` check gets the whole unit. Yield a detail, `(severity, detail)` or `(severity, code, detail)`.
2. A new module goes into `BUILTIN` in `mbk/checks/__init__.py`.
3. A check for one target language goes into that pack's `lang.py` with `needs="lang:<code>"`; a check for one subject into the domain pack's `checks.py` with `needs="domain:<name>"`. `@mask(...)` registers a function that blanks notation in the source before the number check.
4. Test in `tests/test_checks.py`: one unit pair that passes and one that fails with the new code.
5. Prove the change against a finished reference work (see "Release rules").

## Add a language pack

1. Copy `packs/lang/_generic/` to `packs/lang/<code>/` and fill it in by `packs/README.md`.
2. `./mb agents --print translator` (and the other three roles) must render without an error; `./mb freeze` must accept every pattern in `blacklist.tsv`.
3. Test checks from `lang.py` in `tests/test_checks.py`, and the rendered prompts in `tests/test_agents.py`.

## Add a domain pack

1. Make `packs/domain/<name>/` with the files `packs/README.md` lists: a glossary per language pair, head nouns for term mining, notes for the workers, style rules per target language, checks.
2. `./mb agents --print translator` must render with `domain_packs: [<name>]` in a test profile.
3. Test notation checks in `tests/test_checks.py`, in a workspace whose profile names the pack.

## Add an API provider

1. In `mbk/backends/providers.py`, write `def <name>(system, msgs, model, effort, max_tokens, s)`. Read the key with `_key(s, ("<VENDOR>_API_KEY",))` and send with `_post(url, headers, body, s)`. Raise `Retry` for a rate limit, an overload or a network error, and `Failed` for a refusal or a rejected request. Return `Reply(text, tokens_in, tokens_out, truncated, stop, served)`, where `served` is the model the vendor says answered, if it says.
2. Register it in `DRIVERS`, and its key variables in `KEYS` in `mbk/backends/__init__.py`.
3. Test in `tests/test_backends.py` against `Stub`, the local HTTP server there. Assert the path, headers and body the vendor documents, that an output-limit stop counts as truncation, that a rate limit is retried, that a refusal fails, and that the key is never printed.

## Add a command-line preset

1. In `mbk/backends/cli.py`, write a function that returns the command and the text for its standard input for one packet, like `claude()` and `codex()`, and call it from `command()`.
2. Add `"<command>": "<provider>"` to `PRESETS` in `mbk/backends/__init__.py`.
3. When the agent reports tokens or a final message, read them in `usage()`.
4. Test in `tests/test_runner.py` with a stand-in program on `PATH`, as `test_claude_and_codex_presets_with_stand_in_binaries` does.

Any agent runs without a preset: `command` in the profile may be a list, with `{prompt_file}`, `{message}`, `{model}`, `{effort}`, `{workspace}` and `{engine}` filled in. Without `{message}` in the list, the message goes to standard input.

## Release rules

1. Nothing of any work is ever committed. `works/` and the run folders are ignored. Before a push, stage the change and run `python scripts/leakcheck.py`: it compares every tracked file with the source and target units of every workspace, in 8-word sequences, and exits 1 on any overlap.
2. A change to checks, merge or build is proven against a finished reference work, on a copy of its workspace:

   ```bash
   cp -R works/ref works/ref-check
   ./mb -w ref-check merge
   diff -r works/ref/src works/ref-check/src
   ./mb -w ref-check check-all
   ./mb -w ref-check build
   shasum -a 256 works/ref/build/book.md works/ref-check/build/book.md
   ```

   The merge gives the same units, `check-all` reports no error the reference did not have, and the assembled `build/book.md` is the same. A difference is allowed only when it is the change's purpose, and the commit message says so.
