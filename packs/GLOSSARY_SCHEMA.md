# Glossary schema and rules

`glossary.csv` is the only source of terminology. Translators receive the rows that apply to their unit (`./mb brief uNNN`). `./mb check-unit` verifies them by word form, so inflected forms pass.

## Columns

| Column | Meaning |
|---|---|
| `source` | Source-language term; variants separated by `\|`. Matching ignores case and inflection (English: -s, -es, -ed, -ing; other languages: a lemmatizer, else the stem). |
| `target` | Approved target-language term in dictionary form. |
| `alts` | Other allowed renderings, separated by `\|`. Used only when `lock` is `N`. |
| `forbidden` | Renderings that are errors (calques, rejected variants), separated by `\|`. |
| `pos` | `n`, `v`, `adj`, `phr`, `title`. The same `source` may have one row per part of speech. |
| `lock` | `Y`: only `target` is allowed. `N`: `target` or any of `alts`. `F`: informational, presence is not checked (polysemous words such as *face*, *pass*, *out*); `forbidden` is still enforced. |
| `conf` | `high`: attested usage in the target language. `med`: natural in the target language, not attested in the field. `low`: coinage; the first use in each chapter carries the source term in parentheses, and the row is listed in the final report. |
| `note` | Usage note shown to translators. |

A header named by the language code is read the same way as `source` and `target`: a glossary with the columns `en,uk,...` works for an English-to-Ukrainian work.

Hyphenated, spaced and joined spellings of a term are one term in both columns: `finger-palm`, `finger palm` and `fingerpalm` match each other.

## How a term is chosen (orchestrator, before the freeze)

1. Attested usage in the target language wins: its dictionaries and the vocabulary of the field.
2. Otherwise a short, transparent description that a reader understands without a dictionary.
3. Otherwise an adapted loan, written by the target language's current spelling rules.
4. Never a calque a careful native writer would reject (for Ukrainian: Russian calques such as тасовка, рубашка, пальмировка). Put those in `forbidden`.
5. One source term gets one target term. Synonyms in `alts` are for grammar and rhythm (noun vs verb, aspect, case), not for variety.
6. Titles and named techniques that recur in the work get a row (`pos=title`) so cross-references stay consistent.
7. Personal names are not glossary rows. Their spelling in the target goes into `state/brief.md`, and the originals into `dnt.txt`.

## Freeze

`./mb freeze` validates the glossary and the blacklist and records a hash. After the freeze, a change requires `./mb freeze` again and `./mb check-unit --all`; units that now fail go back to a translator.

## Thesaurus

Free variation is allowed only for words that are not glossary terms. Rows with `lock=N` define the complete set of permitted variants for a term; `./mb check-all` reports when a minority variant is used in under 25% of occurrences so the orchestrator can unify it.

## dnt.txt

Words in the source script allowed to remain in the target text: brands and the original spelling of names given once in parentheses. When the source and target scripts differ, every other source-script word raises a warning named after the script (`LATIN` for an English source).
