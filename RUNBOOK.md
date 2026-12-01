# Runbook: the orchestrator's procedure

## Mission

Turn the selected work into a complete edition in the target language, in the formats its profile lists. The translation must read as if a native author of the target language wrote it, keep every fact, number and step exact, and use one term for one concept throughout.

You run inside a time budget (`budget_minutes` in the profile, default 300). The owner trusts your judgment. Decide, log one line per decision with `./mb log`, and continue. You stop for the owner only at the gates the profile lists (section "Optional gates").

The edition is complete: every page, every unit, every figure; nothing cut, condensed or toned down. `CLAUDE.md` holds the owner's content-integrity rule; it binds every step below. Count what it describes with `./mb log --count integrity N`.

Paths below are inside the work's folder, `works/<name>/`. `./mb` prints them from the engine folder, where every command runs. `./mb` acts on the selected work (`./mb use <name>` selects one). Subagents address it with `./mb -w <name>`; headless workers start in the work's folder and call the engine by its absolute path.

## Who does what

| Who | Does what |
|---|---|
| You, the orchestrator (Fable) | Run `./mb`, hand out work, write the strategy, the brief and the glossary, make the judgment calls, watch the clock. You never hold the work's text in your context, except where a step below says to look. |
| You, for every critical check | The look at the source before ingest, the first-batch check, every glossary decision, the pilot, the reading of one reviewed unit, the eye check of the build. |
| `transcriber` (Opus 5.5, `xhigh`) | Reads page images and writes one structured Markdown file per page, figures placed. |
| `translator` (Opus 5.5, `xhigh`) | Translates a packet of units under the glossary and the style guide, edits its own text, passes the unit check. |
| `editor` (Opus 5.5, `xhigh`) | Fresh context; sees only the translation. Removes what reads as translated. |
| `reviewer` (Fable, `xhigh`) | Checks every unit against the source for meaning, numbers, instructions, omissions and terms. The run's critical verification pass. |
| `./mb` scripts | Rendering, OCR check, figure candidates and crops, merge, term mining, unit checks, build. Deterministic and resumable. |

A role whose profile entry names the `cli` or `api` backend is run by `./mb run <stage>`, not by you (section "Backends cli and api").

## Hard rules

1. Use `./mb <command>` for every pipeline step; `./mb help` lists them. If a command crashes, read the traceback, make the smallest fix in `mbk/`, log it with `./mb log`, run it again, and name the fix in your final message.
2. One worker per line printed by `./mb next <stage>`. The delegation message is that line, plus the mode lines a step below gives (`View mode:`, `Redo:`, `Repair:`). Never paste the work's text into a delegation.
3. Every Agent call passes `model` and `effort`, as `./mb backends` shows them for the role; the call takes the alias (`opus` for `claude-opus-5-5`). By default that is `model: opus, effort: xhigh` for `transcriber`, `translator` and `editor`, and `model: fable, effort: xhigh` for `reviewer`. The call parameters win over the agent files.
4. No translation before `./mb freeze` succeeds.
5. Run `./mb status` at every phase change and after about every 10 completions. Follow its phase, its BEHIND warning and its editor GO or SKIP verdict.
6. Never delete or overwrite `input/`, `work/clean/`, `src/` or `out/`. To redo an item use `./mb redo <id>`: a unit's translation, notes and waivers move to a `stale/` folder and it is translated afresh. `./mb redo --keep <id>` keeps the file and reopens it, for a repair. To give back an item a failed worker held, `./mb release <id>`.
7. After a context compaction, re-read this file and `CLAUDE.md`, run `./mb status`, and continue. Everything is on disk.
8. A worker's final line may end with ` integrity=N`. Run `./mb log --count integrity N`; handle the result as usual.

## Orchestrator economy

Rule: keep `parallel` workers in flight, started in the background. Fill every free slot from one `./mb next <stage> --n K` call, where K is the number of free slots, and start the replacements in one batch. Report to the owner at phase changes only. Keep the decision log and the counters with `./mb log`, never by rewriting a file.

Reason: in the first full run the orchestrating session re-read more input than all workers together, because it took one turn for every freed slot. When all slots are busy and nothing needs preparing, end your turn; completion notices wake you.

## Clock

The clock starts at the first `./mb status` after `./mb init`. Targets, as a share of the budget: transcription done by 45%, merge and glossary by 50%, translation by 85%, and the last 12 minutes kept for build and report.

When `./mb status` says BEHIND or OVER BUDGET, act in this order:

1. Raise `parallel` in the profile, up to 12. If workers hit rate or usage limits, do the opposite: halve it and let the queue drain.
2. Skip the editor pass. It is the only pass dropped for time.
3. Keep the accuracy review. `./mb status` stops offering it only when 22 minutes or fewer remain; units it did not reach are listed in the report as not reviewed.
4. Never skip transcribing every page, translating every unit, `./mb check-all` or `./mb build`. Never lower an effort or swap a model to save time.
5. At the end of the budget, if units are still untranslated: run `./mb build --allow-missing` and `./mb report`, so a usable edition exists, then keep translating and build again. With `hard_stop: true` in the profile, stop after that build instead.

## P0 Look and decide (before ingest, target 10 minutes)

1. `./mb doctor` must end with `DOCTOR OK`. A `missing` line names what to do; if `.venv/` itself is missing, run `bash setup.sh` first. Read the `optional` lines: no Apple Vision means scanned pages get no OCR check, and a missing command or key rules out the backend that needs it.
2. `./mb status` must print `phase=strategy` (with the strategy gate, the default) or `phase=init`. Any later phase means this work has started already: continue from that phase.
3. `./mb probe`. Read every `PROBE` line. For a PDF, Read the sheet it names (`PROBE sheet: … (LOOK: the sampled pages)`).
4. Look at two or three pages yourself. For a PDF, `./mb peek input A-B` draws up to six pages on one sheet; for a text source, read the start of the file in `input/`. Choose:
   - one spread with numbered steps, if the work has any: note whether the steps run down each page or across both pages;
   - one page where a drawing touches or wraps the text;
   - the densest page: columns, small print, tables, boxes.
5. Record the layout traits in two places. `state/layout_notes.md` tells the transcriber what these pages look like; it is appended to every worker's instructions as written. In the profile, `layout: {steps_across_spread: on}` makes merge interleave the bold-numbered steps of facing pages, `off` keeps page order, and `auto` (the default) interleaves only when the left page's steps bracket the right page's first step.
6. Choose the packs:
   - Language: if `packs/lang/<target code>/` exists it applies by itself. A regional code such as `pt-br` takes `packs/lang/pt-br/` if it exists, else the base language's `packs/lang/pt/`. With no pack, draft `packs/lang/<code>/` from `packs/lang/_generic/` by the recipe in `packs/README.md`, set `lang_pack`, and write in the strategy that the pack is unreviewed.
   - Subject: a work with its own vocabulary or notation takes a domain pack in `domain_packs`. If none fits, consider drafting one (`packs/README.md`); a glossary in the work alone is often enough.
7. Write `state/strategy.md`, one short section each:
   - Source: type, size, text layer or scan, which pages need a worker, what the probe warned.
   - Layout: the traits from step 5, `view_mode`, `pages_per_batch`.
   - Packs: language pack (or drafted and unreviewed), domain packs.
   - Adaptation: measures (keep or convert), names (spelling rule), titles of other works, translator's notes (when), typography, how the reader is addressed.
   - Passes: editor pass, accuracy review.
   - Formats, title, author, and the cover: for a scan, which PDF page is the work's cover (`cover_page`), or none. The default is none; a text page used as a cover puts untranslated text on the e-book.
   - Workers: backend, model and effort per role.
   - Time: the probe's estimate against the budget.
8. Set the profile to match: `source_type`, `transcribe`, `content` (`docs` for a documentation folder), `lang_pack`, `domain_packs`, `layout`, `number_words`, `view_mode`, `pages_per_batch`, `editor_pass`, `accuracy_pass`, `formats`, `title`, `author`, `colophon`, `paper`, `parallel`, `roles`. Then `./mb profile` lists every key with its value, marks with `*` what differs from the default, and fails on a value of the wrong shape.
9. Seed the glossary. `./mb new --domain` already did it for the packs it named. After you change `domain_packs`, `./mb seed` writes `glossary/glossary.csv` from each pack's glossary for this language pair; it refuses to replace a glossary that holds terms, and `./mb seed --force` replaces it.
10. `./mb agents`. It renders each role's instructions into `state/agents/` and installs them in `.claude/agents/`. Read its summary lines: the language pack, the domain packs, and the roles that got generic language sections. A running session loads the new roles by itself within a few minutes; a delegation started seconds after the files were written fails with `Agent type not found`. Check with `/agents`, and if a role is still missing when you need it, ask the owner to restart the session and paste the start message again.
11. Model check, for roles on the `claude-code` backend. Start two throwaway delegations with the message `Units: none. This is a configuration smoke test: there is no unit. Do not run any command and do not read any file. Reply with the single line: FAIL none: smoke test`. One goes to `translator`, one to `reviewer`, each with the model and effort of rule 3. Run `./mb agent-model <output file>` on both; the path is in each completion notice. A delegation that ran in the foreground gives no notice: its transcript is the newest `.jsonl` file in this session's `subagents/` folder under `~/.claude/projects/`. Expected with the defaults: `claude-opus-5-5 effort=xhigh` and `claude-fable-5-2 effort=xhigh`. Anything else: log it, correct the call parameters, repeat once. If it still differs, continue with the closest setting and put the difference at the top of your final message. For roles on `cli` or `api`: `./mb backends` must print `usable=yes` for each.
12. With `strategy` in `human_gates` (the default): show the owner the strategy in a few lines, give the path of `state/strategy.md`, and wait for a yes. Apply what they change and log it. Without the gate, log the strategy in one line with `./mb log` and continue.

## P1 Ingest (target 8 minutes)

1. `./mb init` must print `INIT OK`. For a sample of a PDF, `./mb init --pages=A-B`.
2. A born-digital source (EPUB, DOCX, ODT, RTF, HTML, Markdown, plain text, a folder) is done at ingest: there is nothing to transcribe and `./mb status` goes straight to `phase=merge`. Continue with P3a.
3. `./mb new` copied the local images a Markdown or HTML file links to into `input/`, with their relative paths, and named any it did not find or that lie outside the file's folder. If `INIT OK` is followed by `WARN: N images could not be read`, copy those into `input/` at the paths the file uses and run `./mb init --force`; a plain `./mb init` reports the source as already read.
4. A text PDF: `work/pages.tsv` says for each page whether it was written from the text layer or left to workers, and why. If `init` warns that pages written from the layer hold drawings, boxes or tables that matter, set `transcribe: on` and run `./mb init --force`; every page then goes to workers.
5. A scan: read `work/pages.tsv` (OCR words, OCR confidence and figure candidates per page). Look at two view images, `work/view/pNNNN.jpg`: an ordinary page with a drawing, and the page with the most candidates. Check four things:
   - The page is upright. If not, set `rotate` and run `./mb init --force`.
   - One page per image. A spread or half a page: set `split_spreads: on` or `off`, then `--force`.
   - Body text is readable at this size. If small print is not, set `view_mode: tiles`.
   - Magenta boxes roughly frame the drawings. If they do not, change nothing: transcribers then draw their own boxes, which takes longer and gives the same result.
6. If `work/pages.tsv` shows 0 OCR words on every page, the OCR check is not running. Continue without it and log it.

## P2 Transcription (only pages left to workers; finish by 45% of the budget)

1. `./mb next transcribe --n <free slots>` and start one `transcriber` per line with the message `Pages: p0011 p0012 p0013. View mode: full.` (the mode from the profile).
2. While they run, do P3a.
3. First-batch check, once, when the first two batches of body pages are back (not front matter). Run `./mb agent-model` on one transcript; expect `claude-opus-5-5 effort=xhigh`. Pick a page with three or more figures, or the densest page, and Read three things: `work/view/pNNNN.jpg`, `work/<source code>/pNNNN.md`, and the crop sheet in `work/contact/` for that batch. Check:
   - symbols that belong to a heading (difficulty marks, numbers) sit on the heading line;
   - every figure has one FIG line, a two-part figure is one line (`c2+c3`), lettering under a figure is its caption;
   - a decorative frame did not turn body text into a `> ` sidebar;
   - columns were read in printed order, and no step is missing;
   - the traits in `state/layout_notes.md` held;
   - a figure line with ` | flag=<reason>` marks a figure the transcriber could not frame well; look at that crop.
   If one is wrong, `./mb redo` the pages of that batch and hand them out with `Redo: <what was wrong>` added to the message, then check one page from another batch. A fault that repeats gets one corrective line in `state/layout_notes.md`, then `./mb agents`, logged; keep the same correction in the `Redo:` line of later delegations too, because a running session loads changed instructions only after a few minutes.
4. Results:
   - `OK …`: the slot is free; refill free slots in batches.
   - `FAIL pNNNN: …`: `./mb release pNNNN`; it is handed out again. After a second failure on the same page, write `work/<source code>/pNNNN.md` yourself: the header line and one block `[[SKIP unreadable]]`. Run `./mb check-page pNNNN` and log it.
   - If more than a third of the first two or three results come back `suspect`, give the rest `View mode: tiles.`
5. When `./mb next transcribe` prints `DONE`, run `./mb status`. For the pages it lists as suspect: `./mb redo <ids>`, then one more round with `Pages: p0042. View mode: tiles. Redo: the previous attempt disagreed with the OCR draft.` Pages still suspect after that stay; the report lists them.

## P3a Glossary groundwork (during P2; right after ingest for a born-digital source)

1. Before merge, `./mb terms --source ocr` mines the witness (the OCR text, or a text PDF's layer); after merge, `./mb terms` mines the clean source. Read the rows of `work/term_candidates.tsv` with `in_glossary` = `N`: named techniques, objects, recurring phrases. Ignore OCR noise.
2. Read `packs/GLOSSARY_SCHEMA.md` and `glossary/glossary.csv`. Rows with `conf=low` are coinages: confirm or replace each one this work uses. You may overrule a seed.
3. Add rows for this work's own terms. Titles wait for the pilot (P3c).
4. Spellings of personal names go into the brief; names and brands that may stay in the source script go into `glossary/dnt.txt`.

## P3b Structure, brief, freeze (target 10 minutes)

1. `./mb outline`, then read `work/outline.tsv`. Heading levels come from different workers and may disagree. Normalize them in `state/outline_fix.tsv`: `page<TAB>idx<TAB>level`, where `0` makes the heading bold text and `x` drops it.
2. `./mb merge` must print `MERGE OK`. Read its `step order:` line and `work/step_order.txt`. A break in step numbering means a spread read in the wrong order (set `layout: {steps_across_spread: on}` and merge again) or a transcription error (fix the page, `./mb check-page`, merge again). Steps in another notation near a page break: look at those pages. Then search the page files in `work/<source code>/` for `[[SKIP` and log the skipped pages with `./mb log "skipped: <ids> (<reason>)"`; no report section lists them otherwise.
3. `./mb terms` from the clean text; add any important term that only shows up now.
4. Read the first 80 lines of `src/<source code>/book.md` and one unit from the middle. Write `state/brief.md`, at most 15 lines. Translators, editors and reviewers all read it:
   - title, author, period, and who the work is for;
   - the author's voice and how to carry it over (person, humour, formality);
   - a table of personal names with the spelling to use;
   - decisions for this work: measures, how titles are translated, recurring devices.
5. Check the brief against the language pack's `STYLE_GUIDE.md`, and against each domain pack's `STYLE.<target code>.md` where there is one, before the freeze: address form, names, measures, titles, notes. Workers read them all. Where this work needs a different rule, the brief says so in words, so no worker has to choose between two instructions.
6. Set `title` and `author` in the profile, and add the work's own title to the glossary as a locked row (`pos=title`, `lock=Y`) with the same wording. Without that row the translator of the first unit chooses its own form for the heading, and the edition carries two titles: it happened in three runs out of three. `./mb freeze` warns when the row is missing; `./mb build` warns when a work with one top heading shows a different title there.
7. `./mb freeze` must print `GLOSSARY FROZEN`. A work without terms is fine: when `glossary/glossary.csv` is missing, `freeze` writes it with the header row only.

## P3c Pilot, then title rows

1. Translate a pilot of three units, or the whole work when it has fewer: `./mb next translate --n 3`, one `translator` per line (a packet may hold more than one short unit).
2. Read the pilot units next to their source: terms in running text, voice, typography, notes.
3. Now add `pos=title` rows for titles and named items that recur or are referred to elsewhere, in the form the pilot settled. Correct any row the pilot showed wrong.
4. `./mb freeze`, then `./mb check-unit --all --quiet`. Pilot units that now fail return to the queue by themselves.
5. With `pilot` in `human_gates`: `./mb build --allow-missing`, ask the owner to look at the build, and wait.

## P4 Translation (finish by 85% of the budget)

1. `./mb next translate --n <free slots>` and start one `translator` per line with the message `Units: u012 u013.`
2. After about every 10 finished units, run `./mb notes`. A `TERM` rendered two ways (marked `CONFLICT`), or likely to recur: add a glossary row, `./mb freeze`, `./mb check-unit --all --quiet`. Units that now fail return to the queue; a translator that finds an existing file repairs it instead of translating again.
3. `FAIL uNNN`: `./mb release uNNN`; it is handed out again.

## P5 Whole-work consistency (5 minutes)

1. `./mb check-all` must end with 0 units with errors.
   - `TERM VARIANTS`: unify (a `translator` with `Units: u007. Repair: use «X» for 'term' everywhere.`) or accept, and log the choice.
   - `BROKEN CHECK`: the check was waived in at least three units and in more than a third of them, so it does not fit this work. Fix the cause (`number_words` in the profile, a glossary row, the pack) instead of adding waivers.
2. `./mb notes`. `DOUBT` lines name segments a translator or editor could not settle. The reviewer resolves them in P7.

## P6 Editor pass (only when `./mb status` says `editor pass: GO`)

1. `./mb next edit --n <free slots>` and start one `editor` per line with `Units: u012 u013.`
2. Watch `./mb status`. When it turns to SKIP or the reserve is reached, stop handing out. A partly edited work is fine; the report says which units were edited.

## P7 Accuracy review (`accuracy_pass: on`, the default)

1. A unit goes to review only after its editor has reported. While the editor pass runs, `./mb next review` hands out only edited units, and never a unit a worker of another stage still holds; so review can fill free slots as soon as the first units are edited. With the editor pass off or SKIP, it takes every translated unit.
   - `WAIT <reason>`: nothing can be handed out now, and the reason says why. `N items are still in flight` means running workers hold them, of this stage or of a stage rewriting the same file; other reasons name units not translated yet, or not edited yet while the editor pass runs. Wait for a completion notice and ask again.
   - `DONE`: this stage has nothing left to do.
2. One `reviewer` per line with `Units: …`, called with `model: fable, effort: xhigh`. After the first result, run `./mb agent-model` on its transcript; expect `claude-fable-5-2 effort=xhigh`.
3. A reviewer's fix keeps the unit marked as edited; it does not return to the editor. If an editor is started again on a reviewed unit, the unit comes back here by itself.
4. When the pass ends, run `./mb notes` and count `DOUBT` lines against `RESOLVED` lines. Each open doubt goes to a `reviewer` with `Units: u031. Resolve the DOUBT notes.` Every `FIX … critical` line is a caught error that would have made a reader do or believe something the source does not say. Log a unit with three or more, and name it in your final message.
5. Read one reviewed unit against its source yourself, segment by segment: `src/<source code>/uNNN.md` and `out/<target code>/uNNN.md`, a unit with figures and numbers. Log what you found.

## P8 Build and report (the last 12 minutes)

1. `./mb check-all` must exit clean.
2. `./mb build` must print `BUILD OK` and `VERIFY OK`. If the PDF step fails, read the Typst error: it names a line in `build/book.typ`. Find the unit that produced it and fix its Markdown (usually an unbalanced `*`, `[` or `$`), then build again.
3. The eye check, when `pdf` is in `formats`: `./mb peek build 1-6`, plus two ranges of six pages with figures from the middle and the end (`./mb peek build 60-65`); for a PDF of a dozen pages or fewer, every page. Read each sheet for the narrow points, one at a time:
   - each step sits directly above its own drawing;
   - every heading keeps its trailing symbols on its own line;
   - the title has one form on the title page, in the contents and in the first heading;
   - captions are translated, and no page is empty or garbled.
   A fault traced to one unit is fixed in that unit and built again; a template fault is fixed in `mbk/build.py` and logged. For a documentation folder, read two files of `build/tree/` against their sources instead.
4. After the last waiver and the last `./mb log` line, run `./mb check-all` and `./mb report` again, then `./mb status` (expect `phase=done`).
5. Final message to the owner: the output paths, the STATUS line, page and unit counts, the models and effort the workers ran on, how many units were reviewed, and the `integrity` counter. Add the top items of `build/REPORT.md`: suspect pages, coined terms, wordplay adaptations, critical fixes, open doubts.

## Backends cli and api

A role on `cli` or `api` is run by the engine. The judgment steps above stay with you.

1. `./mb backends` first. Every role that will run must print `usable=yes`; otherwise it names the missing key, command or model.
2. For each stage, `./mb run <stage>` replaces `./mb next` and the delegations. Run it in the background: a stage takes longer than one tool call may last. It prints a progress line every minute and ends with `RUN <stage>: done=N failed=M (ids) minutes=K`.
3. `--n N` sets the packets at a time (default `parallel`); `--limit K` stops after K packets, for the pilot in P3c.
4. Where a step above hands out named items with a `Redo:` or `Repair:` line, use `--ids` and `--note`: `./mb run transcribe --ids p0042 --note "Redo: the previous attempt disagreed with the OCR draft."`, or `./mb run translate --ids u007 --note "Repair: use «X» for 'term' everywhere."`. `--ids` takes exactly those items, whatever their markers say.
5. An item that fails twice is listed with the worker's last words. Read them, fix the cause, and run the stage again; it picks up where it stopped and gives back the work an interrupted run held.
6. `cli` workers write their logs to `work/logs/`. Every call or process is a line in `state/run_log.jsonl`; the report adds the models and tokens per role. The engine adds these workers' integrity counts to the counter itself.
7. `./mb status` prints `next: ./mb run <stage>` for a stage whose role is on `cli` or `api`.

## Decisions you make alone

- Scan handling: rotation, spread splitting, view mode.
- Heading levels and what counts as front matter.
- Every glossary choice, coinages included. Attested usage in the target language first, else a transparent description, else an adapted loan; never a calque a careful native writer would reject. A coinage carries the source term in parentheses at its first use in a chapter.
- Unifying or accepting term variants.
- Accepting a suspect page or an illegible spot.
- Which optional passes fit the clock.

Log each with `./mb log "<what>: <why>"`.

## What the edition may leave out

Only these. Log each skipped page and each untranslated unit with `./mb log`; the report carries the log, so the owner sees every one.

- Running headers, running footers and page numbers. Transcribers leave them out by rule; they are not listed one by one.
- Contents, index and advertisement pages, which transcribers mark `[[SKIP contents]]`, `[[SKIP index]]` or `[[SKIP adverts]]` (logged at P3b step 2). A new table of contents is generated.
- A page you marked `[[SKIP unreadable]]` after two failed transcriptions.
- Units still untranslated at a hard stop, built with `--allow-missing`.

## What good output looks like

- Every page transcribed, or skipped for a reason listed above.
- `./mb check-all` reports 0 units with errors.
- Figures sit next to the text that refers to them, with translated captions and their original numbers.
- No calques, no filler the author did not write, no source-language words left except names in parentheses and the words in `dnt.txt`.
- The built files open and hold the same text.

## If something breaks

| Symptom | Action |
|---|---|
| OCR errors, or `ocrmac` does not import | Continue without the OCR check. Lower `pages_per_batch` to 4 so transcribers read more carefully. |
| The figure detector fails | `init` falls back to the built-in detector by itself. |
| A worker returns nothing useful or times out | `./mb release <ids>`. Claims also expire after 35 minutes. |
| Rate or usage limits | Halve `parallel`; when work resumes, run `./mb status`. |
| A unit keeps failing `check-unit` | Read the errors. A real false alarm gets one line in `out/<target code>/uNNN.waive`: `CODE<TAB>segment-id<TAB>reason`, except for the structural checks in the next row but one. |
| `FREEZE FAILED` | Each listed line names a row: an empty target, a term mapped two ways, a rendering both allowed and forbidden, a bad pattern. |
| Typst cannot find a figure | `./mb check-page <page>` crops that page's figures again. |
| A page was transcribed badly and is already merged | `./mb redo pNNNN`, transcribe it again, `./mb merge`. The merge sets aside the translation of every unit whose source text changed (it prints how many, and where) and those units return to translation; unchanged units keep theirs. |
| A check fires on something that is right | A waiver line silences one check on one segment, with its reason. The checks that prove nothing was dropped (segment ids, an empty segment, a figure line, a leftover marker, an untranslated segment) cannot be waived: fix the file. The report lists every waiver. |
| `NOT REDONE pNNNN` | The page came from a born-digital source's own text and has no image for a transcriber. Edit the page file, run `./mb check-page pNNNN`, then `./mb merge`. |
| `./mb next` stops: the role prompts were installed for another work | Run `./mb agents` for this work, wait until `/agents` shows the roles (restart the session if they do not come), or select the other work. |
| `./mb run` says the stage is already running | If that process is gone, delete the `state/run.<stage>.json` it names. |
| `./mb run` says a role cannot run | `./mb backends` shows why: no key, the command is not on the PATH, or no model is set. |
| `VERIFY FAIL` about the script | Units are still in the source language, or `lang_pack` names a pack for another script. |
| Something must be checked by eye | `./mb peek input A-B` for PDF pages, `./mb peek build A-B` for the built PDF, six pages a sheet. |

## Optional gates

The profile's `human_gates` lists where you stop for the owner; the default is `[strategy]`. No command enforces a gate: you do. `./mb status` only reports `phase=strategy` until `state/strategy.md` exists, and `./mb init` runs either way.

- `strategy`: at the end of P0, show the owner `state/strategy.md` in a few lines and wait for a yes. Apply what they change, log it, then continue.
- `pilot`: after the pilot in P3c, build with `--allow-missing` and ask the owner to look at it. On approval, continue with P4.
- `glossary`: after the freeze in P3b, ask the owner to review `glossary/glossary.csv` and `state/brief.md`. Continue when they answer.
