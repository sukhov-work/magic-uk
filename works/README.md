# works/

One folder per work, made by `./mb new <name> --from <path> --source <code> --target <code>`. Git ignores everything here except this file: nothing of a work is ever committed.

A work's folder holds `profile.yaml` (its settings), `input/` (the source) and `work/` (pages, OCR and intermediate files). Then come `src/` and `out/` (the translation units in both languages), `figures/`, `glossary/`, `state/` (strategy, brief, decisions, rendered prompts, progress) and `build/` (the finished files and `REPORT.md`).

`works/.current` names the selected work; `./mb use <name>` changes it, and `./mb works` lists them all. `MB_WORKS=<folder>` in front of every `./mb` keeps the works in another folder. Workers then name a work by its full path (`MB_WORK=<path> ./mb …`), which the rule `./mb *` in `.claude/settings.json` does not cover.
