# Language packs and domain packs

A language pack teaches the engine one target language. A domain pack teaches it one subject. Both are folders of plain files, and the work's profile names them: `lang_pack` (empty means `packs/lang/<target code>/` if it exists, else the base language's pack for a regional code such as `pt-br`, else `_generic`) and `domain_packs` (a list). `GLOSSARY_SCHEMA.md` in this folder gives the glossary columns and the rules for choosing a term.

## Language pack: `packs/lang/<code>/`

| File | Read by | What it does |
|---|---|---|
| `STYLE_GUIDE.md` | the translator and the editor | The binding style rules. An agentic worker gets its path and reads it once per session; every `api` request of the translator, editor or reviewer carries it whole. |
| `blacklist.tsv` | `./mb check-unit`, `./mb freeze` | Forbidden patterns. A header line, then rows of four tab-separated columns: `pattern`, `fix`, `type`, `severity`. The pattern is a Python regular expression, matched without regard to case against each translated segment. A match raises `STYLE_<TYPE>` at the row's severity (`ERROR` or `WARN`), with the fix as the advice. `freeze` rejects a row that does not compile. |
| `typography.yaml` | checks, build, verify, prompts, report | Keys laid over `_generic/typography.yaml`. `script` (ISO 15924, such as `Latn` or `Cyrl`): source-script words left in the target raise a warning, and `verify` checks the built files are mostly in this script. `fonts`: the PDF's font families in order of preference, from `fonts/` or the system. `toc_title`: the heading of the contents. `figure_ref`: the stem of the word for "figure", for the figure-reference check. `quotes`, `dash`: checked when set. `illegible`: the word in `[illegible: …]` markers. |
| `lang.py` (optional) | `mbk/lang.py`, `mbk/checks/` | `WORD`, the regular expression of one word; `forms(word)`, the set of its dictionary forms, for matching glossary terms in any inflection; and checks registered with `@check(…, needs="lang:<code>")`. Without it, word forms come from the simplemma lemmatizer when it knows the language, else from stems. |
| `prompts/<role>.md` (optional) | `./mb agents` | A section added to that role's instructions. A missing role takes the section from `_generic`. |
| `prompts/integrity.<role>.md` (optional) | `./mb agents` | Replaces the content-integrity section for that role, for example to state it in the target language. It must keep the `integrity=N` rule, or rendering stops. |

Prompt files take `{{name}}` and `{{#if name}} … {{else}} … {{/if}}`. The names include `source_language`, `target_language`, `work` (book, document or documentation set), `mb`, `style_guide`, `blacklist`, the role flags `transcriber`, `translator`, `editor`, `reviewer`, and the mode flags `agentic` and `api`; `context()` in `mbk/agents.py` lists them all. An unknown name is an error.

## The Ukrainian pack, `packs/lang/uk/`

- `STYLE_GUIDE.md`, in Ukrainian: voice, sentence structure, measures, names and titles, typography, what must not appear, examples. It holds only what is true of Ukrainian for any subject; the rules about cards, hands, patter and magicians' names live in the card-magic pack's `STYLE.uk.md`.
- `blacklist.tsv`: 110 patterns (68 calques, 14 Russianisms, 10 filler phrases, 8 bureaucratic phrases and 10 others); 52 are errors, 58 warnings.
- `typography.yaml`: Cyrillic, «…» and „…“ quotes, the em dash, «Зміст» for the contents, «рис» for figures, «нерозбірливо» for illegible spots.
- `lang.py`: Ukrainian words, word forms through pymorphy3, and four checks: `RUSSIAN_LETTER` (an error), `PARTICIPLE`, `POSSESSIVES`, `DASH_DENSITY` (warnings).
- `prompts/`: sections for the translator, editor and reviewer, and the editor's integrity section in Ukrainian.

## Domain pack: `packs/domain/<name>/`

| File | Read by | What it does |
|---|---|---|
| `glossary.<source>-<target>.csv` | the work's glossary | Seed terms for one language pair, in the columns of `GLOSSARY_SCHEMA.md` or with the language codes as the two term headers. `./mb new … --domain <name>` and `./mb seed` copy it into the work's `glossary/glossary.csv`. |
| `term_heads.<source>.txt` | `./mb terms` | Head nouns, one per line: two- and three-word term candidates must end in one of them. |
| `prompt_notes.md` (optional) | `./mb agents` | Added to every role's instructions. Use `{{#if translator}}` blocks to address one role. |
| `STYLE.<target>.md` (optional) | `./mb agents` | The subject's style rules in one target language, added to the translator's, editor's and reviewer's instructions. Keep a rule here when it is about the subject, and in the language pack's `STYLE_GUIDE.md` when it holds for any subject. |
| `checks.py` (optional) | `mbk/checks/` | Notation checks with `@check(…, needs="domain:<name>")`, and `@mask` functions that blank notation in the source before the number check. |
| `blacklist.<target>.tsv` (optional) | `./mb check-unit`, `./mb freeze` | Forbidden patterns of this subject in one target language, in the form of a language pack's `blacklist.tsv`. |

## The card-magic pack, `packs/domain/card-magic/`

- `glossary.en-uk.csv`: 172 English-Ukrainian rows, from attested usage to coinages marked `conf=low`. There is no glossary for any other pair.
- `term_heads.en.txt`: 57 head nouns such as `shuffle`, `palm`, `force`, `deck`.
- `prompt_notes.md`: what each role must know about a text people perform from: hands, fingers, directions, counts, difficulty stars, card notation, wordplay that counts letters.
- `STYLE.uk.md`: the card-magic rules for Ukrainian: card names, hands, patter, magicians' names.
- `checks.py`: `CARD` (shorthand such as `AS` or `10H` must appear as the target's rank letter and suit symbol; rank letters are known for uk, ru, de, fr, nl and pl) and `SUIT` (every suit symbol of the source stays). A mask keeps card shorthand out of the number check.

## Draft a language pack with a model

1. Copy `packs/lang/_generic/` to `packs/lang/<code>/`.
2. Ask a strong model for three things, one request each:
   - a `STYLE_GUIDE.md` for translating into the language, on the plan of the Ukrainian one: voice, sentences, measures, names and titles, typography, what must not appear, examples;
   - the target language's values for `typography.yaml`;
   - the sections in `prompts/`, with the mistakes translators into this language make most.
   Keep rules about one subject out; they belong in a domain pack.
3. Start `blacklist.tsv` with a few patterns the model is sure of, each one tried against a sentence where it must match and one where it must not. `./mb freeze` rejects a pattern that does not compile.
4. Set `fonts` in `typography.yaml` to families that cover the script. The bundled PT Serif and DejaVu Sans cover Latin, Cyrillic and Greek.
5. Mark the pack unreviewed: make the first line of `STYLE_GUIDE.md` `Unreviewed draft, written by <model> on <date>; no native editor has checked it.` No code reads this line. The strategy names the pack as unreviewed, and `./mb log` records it for the report.
6. Check the result: `./mb agents --print translator` renders it, and a pilot of three units shows whether the rules hold in real text.
7. When a native editor has checked the pack, remove the line.
