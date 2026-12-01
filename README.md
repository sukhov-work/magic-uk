# mb: translate a book, a document or a documentation folder

`mb` turns one work in one language into a finished edition in another language. Language models read, translate, edit and verify the text; scripts do everything that can be checked mechanically, and every step ends in a check that can fail. Out come the formats you ask for: PDF, EPUB, FB2, DOCX, HTML or Markdown, or for a documentation folder the same folder with every file translated.

A work can be a scanned book, a PDF with a text layer, an EPUB, a Word or OpenDocument file, RTF, HTML, Markdown, plain text, or a folder of Markdown files.

How far it has been proven, in short. An earlier version of the engine translated a 228-page scanned book from English to Ukrainian in 145 minutes; nobody has yet checked that edition against its source. This version ran two short texts end to end with live models. The other source types are covered by tests on small files made for the purpose. "What was tested and what was not" gives every row.

## Before you start

- **Your text leaves your machine.** Every page and every unit is sent to the model vendor you choose. Do not feed it anything you may not share with that vendor.
- **It uses a lot of model time.** The first full run kept 8 workers busy for over two hours. On a subscription, expect to meet usage limits; a run can be stopped and resumed. No money figure was measured.
- **A person still has to read the result.** The checks catch dropped text, wrong numbers and wrong terms. Whether the translation reads well is for a reader of the target language to say.
- **Leave the machine awake.** A run is a long session on your computer, not a job on a server.

## Words used here

| Word | Meaning |
|---|---|
| Work | One thing to translate. Each work has its own folder, `works/<name>/`. |
| Profile | The work's settings file, `works/<name>/profile.yaml`. |
| Session | A Claude Code conversation that runs the whole procedure and makes the judgment calls. |
| Worker | A model that does one piece of work: it reads its instructions, writes a file, and runs the check on it. |
| Role | The kind of worker: transcriber (reads page images), translator, editor (polishes the target text without seeing the source), reviewer (compares target with source). |
| Stage | The step a role performs: transcribe, translate, edit, review. |
| Backend | What runs a worker: a Claude Code subagent, a headless command-line agent, or a plain API call. |
| Unit | One piece of the text, cut at headings, that a worker handles at once. |
| Glossary | The table that fixes one target term for each source term. It is frozen, that is locked, before translation starts. |
| Brief | A short note for all workers: the author's voice, the names, the decisions for this work. |
| Pack | A folder of rules for one target language, or for one subject. |
| Waiver | A line that silences one check on one block of text, with its reason. |

## What you need

| Need | Detail |
|---|---|
| A computer | A Mac with Apple Silicon: the only machine it was run on. Scans use Apple Vision, the text recognition built into macOS, as a second reading of every page; text sources do not need it. An Intel Mac and Linux have not been tried by hand. |
| Python | 3.9 or newer: `setup.sh` tries `python3.13` down to `python3.10`, then `python3`. Tested with 3.13. |
| Disk | About 2 GB more for the optional figure detector (PyTorch and one model). |
| One way to run the language models | Claude Code, Anthropic's command-line agent, signed in to an account that offers the models Opus 5.5 and Fable: this is the default way, and the one the full book ran on. Or the `claude` or `codex` command line run without a session. Or an API key for Anthropic, OpenAI or Google, or the address of an OpenAI-compatible server; this last way has not been run with real keys. |

Get the code and install once:

```bash
git clone https://github.com/sukhov-work/magic-uk.git
cd magic-uk
bash setup.sh
```

The script makes `.venv/`, installs everything there with pip (pandoc and Typst come as Python packages), and ends with `./mb selftest`, which must print `SELFTEST OK`. `WITH_YOLO=0 bash setup.sh` skips the optional figure detector; scans then use a simpler built-in detector.

`./mb doctor`, which `setup.sh` runs last, shows on one screen whether this machine is ready. Each line is `ok`, `missing` or `optional`, with what to do: Python, every package, pandoc, Typst, the fonts, Apple Vision, the figure detector, the `claude` and `codex` commands and the API keys. It ends with `DOCTOR OK` or `DOCTOR FAIL`, and names keys without printing their values.

## Translate something

This is the default way: a Claude Code session orchestrates the run. It follows the procedure in `RUNBOOK.md`, makes the judgment calls, and starts one worker (a Claude Code subagent) per piece of work.

1. Create the work. This copies the source into a new folder `works/mybook/`, writes its settings file `works/mybook/profile.yaml`, and selects the work for every later command:

   ```bash
   ./mb new mybook --from ~/Downloads/book.pdf --source en --target uk
   ```

   The name takes lower-case letters, digits, `.`, `_` and `-`. Languages are codes such as `en`, `uk`, `de` or `pt-br`. For a Markdown or HTML file, the local images it refers to are copied with it. When a domain pack (terms and checks for one subject, see "Languages and subjects") fits the work, add `--domain <pack>`, for example `--domain card-magic`. Its glossary for the language pair then seeds the work's glossary.
2. Open `works/mybook/profile.yaml` in an editor and set what you already know: `formats` if you want others than PDF, EPUB and FB2, and `human_gates: []` if nobody should be asked anything. The session fills in the rest, the title and author included. `./mb profile` prints every setting with its value and names a wrong one in one line.
3. In the repository folder, where `./mb` is, start Claude Code on Fable:

   ```bash
   claude --model fable
   ```

4. Paste this message:

   ```text
   Read CLAUDE.md and RUNBOOK.md. Run ./mb status. Then carry the selected work through to a built edition, starting from the phase that status names.
   ```

5. The session looks at the source and writes a plan for it (the strategy, described below). Then it shows you the plan and waits. Reply `yes`, or say what to change. To run without this question, set `human_gates: []` in the profile before you paste the message.
6. Wait. The session reports at each change of phase. `./mb status`, typed in another terminal, shows the clock, the progress and the phase at any time.
7. Collect the result from `works/mybook/build/`: `book.pdf`, `book.epub`, `book.fb2` and `book.fb2.zip` by default, and `REPORT.md`, the list of everything worth a human look.

The same message resumes an interrupted run: open a new session in the repository folder and paste it again. The run's state is files in the work's folder, so a new session picks up where the last one stopped. To stop a run, end the session; workers already started finish their piece or time out.

The repository's `.claude/settings.json` lets the session run `./mb` commands and edit files without asking each time. It asks before anything else.

The session writes each worker's instructions into `.claude/agents/` for the work in hand. A session that is already running loads them by itself within a few minutes; a worker started in the first seconds fails with "Agent type not found". If you see that, wait a few minutes and tell the session to start the worker again. Tools that your Claude Code setup starts with a session may leave files of their own in this folder; git ignores the ones seen so far.

With several works, `./mb works` lists them, `./mb use NAME` selects one, and `./mb -w NAME <command>` acts on one without selecting it.

### A folder of documentation

1. Create the work from the folder:

   ```bash
   ./mb new mydocs --from ~/projects/site/docs --source en --target de
   ```

2. Open `works/mydocs/profile.yaml` and set `content: docs`. The result is then the same folder translated, and no book is built.
3. Start the session and paste the same message as above.
4. Collect `works/mydocs/build/tree/`: every Markdown file under its own name and path, translated; every other file copied as it was.

What stays untouched in each file: code blocks and inline code, the targets of links, placeholders such as `{name}` and `%s`, HTML tags, and the keys of the front matter (the block between `---` lines at the top). In the front matter only the values of `title`, `description`, `summary` and `sidebar_label` are translated. A check compares each of these with the source. A term that must stay in the source language gets a glossary row whose target is the same word.

This path is covered by tests on small folders. No full documentation set has been run through live workers yet.

## What can I feed it

`./mb probe` and `./mb init` recognise the type by themselves; `source_type` in the profile overrides the guess.

| Source | `source_type` | What happens | What does not carry over |
|---|---|---|---|
| Scanned PDF | `scan-pdf` | Every page is rendered, straightened and split if it is a two-page spread. Apple Vision reads it as a check. Workers transcribe every page from the image. | Any text layer an earlier OCR left on the scan is ignored. Without Apple Vision there is no second reading, so a dropped or invented line goes unnoticed. |
| PDF with text | `text-pdf` | Simple pages (one column, no pictures, boxes or small print) are written from the text layer. Every other page goes to a worker, with the layer as the check. | With `transcribe: off`, drawings, boxes and tables on pages written from the layer are lost; `./mb init` names those pages. |
| EPUB | `epub` | Read by pandoc, cut at the top headings, images copied out. | The date in the metadata. |
| DOCX | `docx` | Read by pandoc. | A second paragraph inside a list item becomes a list item of its own. |
| ODT | `odt` | Read by pandoc. | The document title becomes plain text, code blocks become ordinary paragraphs, and a figure caption becomes a paragraph after the figure. |
| RTF | `rtf` | Read by pandoc. | Footnotes are lost, text included. Numbered lists become numbered paragraphs, block quotes plain paragraphs, a table's header an ordinary row, and a figure caption a paragraph after the figure. |
| HTML | `html` | Read by pandoc. The `<title>` is kept only when the body has no top heading. | Comments, element ids and classes. |
| Markdown file | `markdown` | Read by pandoc. | Comments, heading ids and attributes. |
| Plain text | `text` | Paragraphs at blank lines; short lines such as verse keep their breaks. | Headings: the text has none, so it is cut into pieces by size alone. Characters such as `#` and `*` stay literal. |
| Folder of Markdown files | `tree` | Every `.md` file becomes pages in path order; front matter stays one block. With `content: docs` the build writes the folder back. | Hidden folders and `node_modules` are skipped. Files that are not Markdown, images included, are not translated; the build copies them unchanged into the translated folder. |

Every edition is set again from Markdown: the original fonts, colours and page layout are not kept. In documents read by pandoc, headings deeper than four levels become bold text and images on the web stay links. A text file that is not UTF-8 is read as Windows-1252. The last column was measured on one test document that pandoc wrote in each format and the adapter read back; real files from other programs may differ.

Whatever the source, it ends up as one Markdown text cut at its headings into units. A unit is closed at the first paragraph break after 2,300 words, so it holds up to roughly 2,500; a text with many short sections gets many short units. Every block in a unit carries an id the checks follow. One worker gets one or more consecutive units at once, up to 2,600 words together. The glossary, `glossary/glossary.csv` in the work's folder, fixes one target term per source term; it is frozen before translation starts, and every unit is checked against it.

## How it decides what to do

1. `./mb probe` samples at most eight pages of the source, without any model, in a few seconds. It reports the type, the text layer, OCR confidence, columns, spreads, figures, the language, the size, the number of pages workers must transcribe and a time estimate. For a PDF it draws the sampled pages on one sheet in `work/contact/`.
2. The session looks at that sheet and at two or three pages itself. It then writes `state/strategy.md` inside the work's folder:
   - how to read the source, and which pages need a worker;
   - the layout traits workers must know, such as numbered steps across facing pages;
   - which language pack (rules for the target language) and domain packs (rules for the subject) apply, or that a pack for a new target language will be drafted and is unreviewed;
   - adaptation decisions: measures, names, titles of other works, translator's notes, typography, how to address the reader;
   - which passes run (editing, accuracy review) and which formats are built;
   - the time estimate against the budget.
3. It sets the profile to match and writes `state/layout_notes.md`, which every worker's instructions end with.
4. You confirm. The profile's `human_gates` is `[strategy]` by default: `./mb status` reports `phase=strategy` until `state/strategy.md` exists, and the session shows you the strategy and waits for your answer. You are asked whether the plan is right; reply `yes`, or name what to change, such as a pack, a pass, a format or an adaptation rule. With `human_gates: []` nobody is asked and the session goes on by itself.

## Three ways to run the workers

A worker is anything that can follow an instruction file and write a file. Four roles do the four stages of a run: the transcriber transcribes, the translator translates, the editor edits and the reviewer reviews. A backend is what runs a role, and each role can run on a different one.

| Backend | Who runs the loop | What you need | Choose it when |
|---|---|---|---|
| `claude-code` (default) | A Claude Code session starts one subagent per line that `./mb next` prints. | Claude Code with Opus 5.5 and Fable. | Scans and first runs: the session also does the checks no script can, such as looking at the first transcribed pages and at the built PDF. |
| `cli` | `./mb run <stage>` starts one headless agent process per packet of work. | The `claude` or `codex` command line, or any agent command you describe in the profile. | Unattended runs, or a vendor's own agent. |
| `api` | `./mb run <stage>` sends one request per packet, writes the files, runs the check, and sends the errors back, up to `repair_rounds` times (default 3). | An API key in the environment, or the address of an OpenAI-compatible server. | Any model reachable over HTTP. |

Defaults for Anthropic: the transcriber, translator and editor run on Opus 5.5 at effort `xhigh`, the reviewer on Fable at `xhigh`. Effort is how much the model may reason before it answers; Anthropic's levels run `low`, `medium`, `high`, `xhigh`, `max`. For other vendors the engine never guesses a model id; the profile names it. Write the model id where the snippets show `<model id>`.

A role on OpenAI through the API (the key goes in `OPENAI_API_KEY`):

```yaml
roles:
  translator:
    backend: api
    provider: openai
    model: "<model id>"
    effort: high
```

A role on Google through the API (the key goes in `GEMINI_API_KEY` or `GOOGLE_API_KEY`):

```yaml
roles:
  editor:
    backend: api
    provider: google
    model: "<model id>"
```

Every role on a headless command line, one process per packet (`claude -p` with the Anthropic defaults above):

```yaml
backend: cli
```

`command: codex` with a `model:` runs a role on the Codex command line instead. `provider: openai-compatible` with a `base_url:` reaches a local server or a gateway; `api_key_env:` names the variable holding its key, if it needs one.

How headless workers are kept in bounds:

- A worker starts in its own work's folder. It can write only there, and it can run the engine only for that work. The `claude` worker is held by its permission settings: in a live run, a write into the engine and one into another work were both refused. The `codex` worker is held by its sandbox: a write into the engine was refused live, and the setting that closes its temporary folders was checked with Codex's sandbox tool, not in a model run.
- A role runs on the model its profile names and on no other. Claude Code's advisor, a second model a session may consult, is switched off for workers; `advisor: true` on a role allows it.
- An effort level your account does not offer for a model fails the worker at once. The vendor's message is in `works/<name>/work/logs/`, and `./mb run` names the log.

`./mb backends` shows, for each role, the backend, provider, model and effort, and whether it can run now. It calls no model. With `cli` or `api`, `./mb run <stage>` replaces the subagents; it is safe to stop and start again. The judgment steps (strategy, glossary, brief, the look at the result) still need a person or an orchestrating agent. `AGENTS.md` is the entry point for an agent that is not Claude Code. A person runs a work by hand in this order:

1. `./mb new …` as above, then set the backends in the profile and check them with `./mb backends`.
2. `./mb probe`, write `state/strategy.md` (a few lines are enough), then `./mb init`.
3. For a scan or a PDF with pages left to workers: `./mb run transcribe`.
4. `./mb merge` and `./mb terms`; add the terms you decide on to `glossary/glossary.csv`, write `state/brief.md` (the voice, the names, the decisions), then `./mb freeze`.
5. `./mb run translate`, `./mb run edit`, `./mb run review`.
6. `./mb check-all`, `./mb build`, `./mb report`.

`RUNBOOK.md` gives every step in full.

## Languages and subjects

A language pack, `packs/lang/<code>/`, teaches the engine one target language: a style guide, forbidden patterns, typography (script, quotes, dashes, fonts), optional word-form matching and checks, and a section for each worker's instructions. A domain pack, `packs/domain/<name>/`, teaches one subject: a seed glossary per language pair, notation checks, and notes for the workers.

| Pack | Ships | What it holds |
|---|---|---|
| `packs/lang/uk` | Ukrainian | Style guide, 110 forbidden patterns, word forms through pymorphy3, four Ukrainian checks. |
| `packs/lang/_generic` | any other target language | General rules in place of a pack. |
| `packs/domain/card-magic` | card magic | 172 English-Ukrainian glossary rows, card-notation checks, notes for the workers, and the subject's style rules for Ukrainian. |

A target language without a pack gets `_generic`: general instructions, no script or quotation-mark checks, no forbidden patterns, and word forms from the simplemma lemmatizer when it knows the language, else from word stems. The session can draft a pack for a new language from `_generic`; the strategy then says the pack is unreviewed. `packs/README.md` describes every file of a pack.

A domain pack's glossary seeds the work's glossary: `./mb new … --domain <pack>` does it when the work is made, and `./mb seed` does it later for the packs the profile names. `./mb seed` refuses to replace a glossary that already holds terms; `./mb seed --force` replaces it.

## Settings you change most

The profile is `works/<name>/profile.yaml`, one list of settings; only `roles` and `typography` hold settings of their own. Only `source_lang` and `target_lang` are required, and `./mb new` writes both.

| Key | Default | What it does |
|---|---|---|
| `title`, `author`, `colophon` | empty | Title page and metadata of the edition, in the target language. |
| `formats` | `[pdf, epub, fb2]` | Also `docx`, `html`, `md`. |
| `content` | `book` | `docs` writes a documentation folder back as `build/tree/`. The default formats do not apply to it: a book is built as well only when the profile itself lists `formats`. |
| `transcribe` | `auto` | `on` sends every PDF page to workers; `off` writes every page of a text PDF from its layer. |
| `lang_pack`, `domain_packs` | empty | Empty language pack means the target language's pack if there is one, else `_generic`. |
| `backend`, `roles` | `claude-code`, none | Who runs each role; see above. |
| `budget_minutes` | 300 | The run's clock. To meet it the session drops the editing pass, and nothing else. At the end of the budget it builds what exists, with untranslated units left in the source language and listed, and then goes on translating; `hard_stop: true` makes it stop there. |
| `parallel` | 8 | Workers at work at the same time. |
| `editor_pass` | `auto` | Runs when the clock allows; `on` or `off` decides. |
| `accuracy_pass` | `on` | The reviewer checks every unit against the source. |
| `human_gates` | `[strategy]` | Where the orchestrating session stops for your answer: `strategy` (before the run), `pilot` (after the first three translated units), `glossary` (after the freeze); `[]` runs unattended. The session keeps these stops; `./mb` itself blocks no command. |
| `typography` | empty | Overrides the language pack for one work: contents title, quotation marks, dash, the word for "Fig.", fonts. Use it for a language without a pack or a script the bundled fonts lack. |
| `view_mode` | `full` | `tiles` shows transcribers each page in two halves, for small print. |
| `paper` | `a5` | PDF paper size, a Typst name such as `a4` or `us-letter`. |
| `cover_page` | 0 | For a scan: the page of the PDF to use as the cover of the e-books. 0 means no cover. The session sets it in the strategy when the scan has a cover page. |

Every key and its default is in `DEFAULTS` in `mbk/common.py`; `DESIGN.md` explains them.

## After the run

`build/REPORT.md` lists what deserves a human look:

- pages that disagree with the OCR check, and figures a transcriber flagged;
- units with illegible spots, units not edited or not reviewed, units still failing a check;
- every waiver in force (a check silenced for one block, with its reason), and every waiver that was refused: the checks that prove nothing was dropped cannot be waived;
- checks waived in at least three units and in more than a third of them, which therefore count as broken; terms rendered two ways; coined terms; pages that were skipped;
- every translator and editor note;
- the counters, the models and tokens of `cli` and `api` runs, and the session's decision log.

To change a term after the run:

1. Edit `works/<name>/glossary/glossary.csv`.
2. Run `./mb freeze`, then `./mb check-unit --all`. Units that now fail go back to the translation queue.
3. Have them repaired: ask the session, or run `./mb run translate`. Then run `./mb check-all` and `./mb build`.

To redo a page or a unit, run `./mb redo p0042` or `./mb redo u012`; the item is handed out again. A redone unit's translation, notes and waivers move to a `stale/` folder beside it and the unit is translated afresh; `./mb redo --keep u012` keeps the file and only reopens it, for a repair. A redone page needs `./mb merge` afterwards. Units whose source text changed have their old translation set aside in the same way and return to translation; unchanged units keep theirs. A page that came from a born-digital source's own text has no page image, so `redo` refuses it: edit the page file and run `./mb check-page p0042`.

Nothing a model or a person wrote is deleted: what no longer applies moves to a `stale/` folder.

A translator that finds an existing file repairs it instead of starting over, so say what to change. In a session the delegation carries it (`Units: u012. Repair: …`); with `cli` or `api`, `./mb run translate --ids u012 --note "Repair: …"` does the same.

To resume: a session starts again from `./mb status` with the same message as above. `./mb run <stage>` can be started again; it gives back the work an interrupted run held. A worker's claim on an item expires after 35 minutes.

## What was tested and what was not

On an Apple Silicon Mac, `./mb selftest` ran in 18 seconds and the 198 tests in `tests/` in 151 seconds.

| What | Status |
|---|---|
| Every script on a synthetic 3-page scan, English to Ukrainian with both packs: OCR, figure detection and cropping, a dropped paragraph caught, merge, glossary, three planted errors caught, PDF, EPUB and FB2 built and read back | Passes: `./mb selftest`, scan leg (`mbk/selftest.py`), with real Apple Vision on macOS |
| A Markdown file, English to German without a language pack, to DOCX, HTML and Markdown | Passes: `./mb selftest`, text leg |
| Every source type on sources made inside the tests: scans with and without OCR, text-PDF page decisions, Markdown, HTML, EPUB, DOCX, ODT, RTF, plain text, folders | Passes: `tests/test_adapters.py`, `tests/test_probe.py` |
| Merge, word forms, checks, page check, prompts, scheduler, build | Passes: `tests/test_merge.py`, `test_lang.py`, `test_checks.py`, `test_pagecheck.py`, `test_agents.py`, `test_sched.py`, `test_build.py` |
| Making and selecting works, glossary seeding, `./mb doctor` | Passes: `tests/test_workspace.py`, `test_doctor.py` |
| The `api` loop (repairs, retries, waivers, interruption) and the `cli` loop with stand-in `claude` and `codex` programs | Passes: `tests/test_runner.py`, with an offline fake provider |
| A scan end to end in a Claude Code session, the default way | Ran live on this version, twice, on a small scale: a 3-page synthetic scan with two drawings. In the second run nothing was prepared beyond `./mb new`. The session probed the scan, wrote its strategy, chose a domain pack, set the profile, wrote the workers' instructions, stopped for the owner's yes, and then built PDF, EPUB and FB2: about 20 minutes in all. The workers' transcripts show Opus 5.5 and Fable at `xhigh`; the checks ended with 0 errors. |
| A full scanned book | Ran once, on the version before this one: 228 pages, English to Ukrainian, every phase. This version reproduces that run's units, checks and assembled text from its files; it did not transcribe or translate the book again. No person has yet read that edition against the source. |
| A born-digital text through the `cli` backend with the `claude` command line | Ran live: a 7,089-word story from Markdown, English to Ukrainian, with the Ukrainian pack; PDF, EPUB, FB2 and Markdown built. All 3 units passed translate, edit and review before workers were confined to their work. After that change, one unit of about 2,300 words was translated, edited and reviewed again in 4, 3 and 2 minutes, each role on its own model. |
| The same backend with the `codex` command line, into a language without a pack | Ran live on this version: a 1,105-word text, English to German, through all three stages at effort `medium`; PDF, EPUB and Markdown built. |
| Directed repair (`./mb run <stage> --ids … --note …`) | Ran live on both command lines, one unit each. |
| The `api` backend with real keys (`anthropic`, `openai`, `google`, `openai-compatible`) | Not run. No keys existed on the build machine: the four providers are tested only against a local stub that checks the request shapes taken from each vendor's documentation (`tests/test_backends.py`). Expect to fix something on the first live call. |
| Transcription through the `cli` or `api` backend | Not run live; covered by tests with stand-in workers only. |
| Scripts other than Latin, Cyrillic and Greek | Not run. The bundled fonts cover those three; other scripts need a font named in the profile's `typography`. |
| A folder of documentation with live workers | Not run. Tests build small folders back with stand-in translations (`tests/test_build.py`, `tests/test_adapters.py`). |
| A session resumed after an interruption | Not run on this version. The first full run was resumed by this rule; the stage runner's resume is tested with a stand-in provider. |
| Linux and Intel Macs | Not run by hand. A workflow runs the tests on Ubuntu at every push; scans there get no OCR check. |
| Python 3.9 to 3.12 | Not run. Every file compiles under 3.9; the tests ran on 3.13 only. |

## Time and cost

Measured on one run only: the first full run (a 228-page scanned book, English to Ukrainian, 34,217 source words, 644 figures, 8 workers at a time).

| Phase | Minutes | Rate |
|---|---|---|
| Transcription | 61 | 3.7 pages a minute |
| Merge and glossary | 9 | |
| Translation (70 units) | 32 | about 1,070 source words a minute |
| Editing | 20 | |
| Accuracy review | 10 | |
| Build, fixes, final build | 13 | |
| Total | 145 | |

Transcription cost about as much as translation and editing together. A source with reliable text skips it: at these rates a born-digital text of 34,000 words takes about 84 minutes. `./mb probe` makes this estimate for your source and your `parallel`; it assumes the rates grow in proportion to the number of workers, which was measured only at 8. No money figure was measured. For `cli` and `api` runs the report lists calls and tokens per role; the `claude-code` backend records none, and Claude Code shows its own usage.

## Copyright

The tool translates what you give it. You are responsible for having the right to translate the work and to distribute the result. Nothing of a work is ever committed: `works/` is ignored by git, and `scripts/leakcheck.py` checks the tracked files before a push.

The code has no licence yet; its owner has not chosen one. Until a licence file appears here, ask the owner before you copy, change or pass the code on. The bundled fonts keep their own licences, in `fonts/`.

## Where to go next

- `RUNBOOK.md`: the procedure the orchestrating session follows, phase by phase, with the clock rules and what to do when something breaks.
- `DESIGN.md`: the contracts between the parts, the decisions and their reasons, the measured run.
- `CONTRIBUTING.md`: how the code is laid out, how to add a source type, a check, a pack, a provider, and the release rules.
