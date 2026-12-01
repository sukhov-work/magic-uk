# mb: translate a book, a document or a documentation folder

`mb` is a command-line tool that turns one work in one language into an edition in another. Language models read, translate, edit and review the text. Scripts then check each piece against the source: that nothing was dropped, and that numbers, terms and figures match.

| You give it | You get |
|---|---|
| A PDF (scanned or with text), EPUB, DOCX, ODT, RTF, HTML, Markdown or plain text | PDF, EPUB and FB2 by default; DOCX, HTML or Markdown on request |
| A folder of Markdown documentation | The same folder, every file translated |

It runs on your Mac inside Claude Code, Anthropic's command-line agent. A Claude Code session plans the work, asks you once, and then does the rest.

## Know before you start

- **Your text goes to a model vendor.** Feed it only what you may share with that vendor, and only what you have the right to translate.
- **It uses a lot of model time.** A 228-page scanned book kept 8 models busy for about two and a half hours. You may meet your plan's usage limits; a run can be stopped and resumed.
- **A person still has to read the result.** The checks catch dropped text and wrong numbers and terms. They do not judge style.
- **It is young.** One full book and three short works have gone through it. `MANUAL.md` lists what was tested and what was not.

## Install

You need:

- a Mac with Apple Silicon;
- Python 3.9 or newer;
- Claude Code, installed and signed in, with the models Opus 5.5 and Fable. If `claude --model fable` starts a session, you have what you need.

```bash
git clone https://github.com/sukhov-work/magic-uk.git
cd magic-uk
bash setup.sh
```

The script installs everything into the folder `.venv/` and must end with `SELFTEST OK` and `DOCTOR OK`. If it ends differently, its last lines name what is missing; fix that and run it again. `./mb doctor` repeats the check at any time.

`setup.sh` also downloads a figure detector of about 2 GB. It frames drawings in scanned books more reliably. Everything works without it: `WITH_YOLO=0 bash setup.sh` skips it.

## Translate something

1. Create the work. This copies your file into a new folder, `works/mybook/`, and makes it the work that later commands act on:

   ```bash
   ./mb new mybook --from ~/Downloads/book.pdf --source en --target uk
   ```

   Languages are ISO codes such as `en`, `uk`, `de`, `pt-br`. You do not need to know whether your PDF is a scan; the tool finds out.

2. Start Claude Code in this folder:

   ```bash
   claude --model fable
   ```

3. Paste this message:

   ```text
   Read CLAUDE.md and RUNBOOK.md. Run ./mb status. Then carry the selected work through to a built edition, starting from the phase that status names.
   ```

4. Answer once. The session looks at your source and shows you its plan: how it will read the pages, how names and measures are handled, which formats it builds. Reply `yes` if you have no wish to change anything; the defaults are sensible.
5. Leave it running. It asks you again only if it needs a command other than `./mb` or a file edit. `./mb status` in another terminal shows the progress.
6. Collect the edition from `works/mybook/build/`: `book.pdf`, `book.epub`, `book.fb2`, and `REPORT.md`, the list of everything worth a human look.

If the session stops, for example at a usage limit, start a new one later and paste the same message. It continues where the last one stopped.

### A folder of documentation

Create the work from the folder. Then add one line to `works/mydocs/profile.yaml` before you start the session:

```bash
./mb new mydocs --from ~/projects/site/docs --source en --target de
```

```yaml
content: docs
```

The result is `works/mydocs/build/tree/`: the same files and paths, translated. Code, link targets and placeholders stay as they are.

## Settings you may want

Each work has one settings file, `works/<name>/profile.yaml`. The session fills in most of it. To set something yourself, edit the file after `./mb new` and before you start the session.

| Setting | Default | Meaning |
|---|---|---|
| `formats` | `[pdf, epub, fb2]` | Also `docx`, `html`, `md`. |
| `human_gates` | `[strategy]` | The session shows its plan and waits, as in step 4. `[]` runs without asking. |
| `budget_minutes` | 300 | The time the session plans for. When it runs out, the session builds what exists and goes on translating. |
| `parallel` | 8 | Models at work at the same time. Lower it if you meet usage limits. |
| `paper` | `a5` | PDF page size, for example `a4`. |

`./mb profile` prints every setting and names a wrong one.

## Commands you will use

| Command | What it does |
|---|---|
| `./mb status` | Where the run stands and what comes next. |
| `./mb works`, `./mb use NAME` | List your works; choose the one that commands act on. |
| `./mb doctor` | Whether this machine is ready. |
| `./mb build` | Build the edition again. |
| `./mb help` | Every command. |

## Other languages, other models

- **Other languages.** Any pair can be translated. Ukrainian has a tuned set of style rules and checks; other target languages get general ones, and the session can draft a set for yours.
- **Other models.** Translating, editing and reviewing can each run without a session, on the `claude` or `codex` command line. They can also run on Anthropic, OpenAI or Google with an API key, but that path has not been tried with real keys yet.

`MANUAL.md` explains both.

## Where to read more

| File | For |
|---|---|
| `MANUAL.md` | Every source type and its limits, all settings, other models, fixing text and terms after a run, what was tested, timings. |
| `CLAUDE.md`, `RUNBOOK.md` | What the session is told, and the procedure it follows. |
| `DESIGN.md`, `CONTRIBUTING.md` | How the parts fit, and how to add a source type, a check, a language or a provider. |

## Licence

MIT, see `LICENSE`. The bundled fonts keep their own licences in `fonts/`. Your works stay out of git: `works/` is ignored.
