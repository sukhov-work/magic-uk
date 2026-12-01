"""./mb <command> : one entry point for every pipeline step."""
import os, sys

NO_WORKSPACE = ("new", "use", "works", "selftest", "agent-model", "version", "probe", "doctor")

HELP = """usage: ./mb [-w WORK] <command>
  doctor                    is this machine ready: Python, packages, pandoc, Typst, fonts, OCR, workers and their
                            logins, keys, and the selected work's profile
  new NAME --from PATH --source LANG --target LANG [--domain PACK,...]   create works/NAME with a profile and a
                            glossary (seeded from the domain packs), and select it
  use NAME                  select the work that later commands act on
  works                     list the works and show which one is selected
  profile                   every profile key with its value, * where it differs from the default; fails on a
                            value of the wrong shape
  seed [--force]            the glossary from the seeds of the profile's domain packs (refuses to replace terms)
  probe [PATH]              look at the source: type, text layer, scan quality, layout, size; suggests a strategy
  agents [--print ROLE [--mode api]]   render the role prompts for this work into state/agents/ and install
                            them in .claude/agents/; --print shows one prompt and writes nothing
  run STAGE [--n N] [--limit K] [--ids ID ... [--note TEXT]]   run a stage through the cli or api backend,
                            without an orchestrating session; N packets at a time, at most K packets (a pilot);
                            safe to stop and run again. --ids: exactly these items, whatever their markers say;
                            --note: one more line for the worker, such as "Repair: ..." or "Redo: ..."
  backends                  per role: backend, provider, model, effort, and whether it can run now
  log TEXT                  append one line, stamped with the run minute, to state/decisions.md
  log --count NAME [N]      add N (default 1) to a counter in state/counters.json and print the total
  init [PATH] [--force] [--pages=A-B]   read the source (profile source and source_type; PATH overrides)
                            into pages: a scan is rendered with an OCR witness, figure candidates and views;
                            a text PDF writes simple pages from its text layer; a document or a docs tree
                            is converted and done. --pages=A-B takes only those PDF pages (a sample run)
  status                    clock, progress, phase, next action
  next transcribe|translate|edit|review [--n N]   hand out work; one printed line is one worker
  release ID ...            return claimed pages/units to the queue (a worker failed or was stopped)
  redo [--keep] ID ...      a page loses its done-marker (not a page an adapter wrote itself); a unit's translation,
                            markers, waivers and notes move to out/<lang>/stale/ and it is translated again;
                            --keep clears only a unit's markers, for a repair
  check-page pNNNN ...      validate transcriptions, compare with the witness, crop figures
  outline                   list headings for level fixes
  merge [--allow-missing]   pages or sections -> translation units with segment ids
  terms [--source ocr|book] term candidates for the glossary, from the witness (ocr) or the merged source text
  freeze                    validate and lock glossary + blacklist (an empty glossary is written if none exists)
  brief uNNN ... [--target-only]   everything a translator needs for a unit; --target-only leaves out
                            source-language text (the editor's brief)
  gloss uNNN ...            glossary rows for a unit
  check-unit uNNN ... | --all [--edited|--reviewed] [--quiet]
  check-all                 whole-work QA and term-variant report
  notes                     aggregate translator notes and off-glossary terms
  build [--allow-missing]   the formats the profile lists (pdf epub fb2 docx html md); a docs tree into build/tree/
  verify                    open each built output, read its text back, check its script
  report                    build/REPORT.md: progress, every flag raised, counters, models used
  peek input|build [A-B]    contact sheet of up to 6 pages of the source or of the built PDF
  agent-model TRANSCRIPT    model and effort a subagent really ran on (path from its completion notice)
  selftest                  a synthetic scan and a born-digital text through every script (no LLM), ~1 min
  version                   the engine version
"""


def work(w):
    """-w W selects the work for this command. Under an MB_WORK that names another work it is refused: a worker
    started on one work cannot act on another."""
    if (os.environ.get("MB_WORK") or "").strip():
        from . import common
        if common.place(w) != common.WS:
            sys.exit(f"ERROR: -w {w} names another work than MB_WORK ({common.WS}); a worker acts on its own work only")
    os.environ["MB_WORK"] = w


def main():
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] in ("-w", "--work"):
        work(a[1])
        a = a[2:]
    if not a or a[0] in ("-h", "--help", "help"):
        print(HELP)
        return
    cmd, rest = a[0], a[1:]
    if os.environ.get("MB_CWD") and (cmd in ("new", "use") or cmd == "agents" and "--print" not in rest):
        sys.exit(f"ERROR: ./mb {cmd} writes outside the workspace and is not for a worker (MB_CWD is set)")
    if cmd == "version":
        from . import __version__
        print(f"mb {__version__}")
        return
    if cmd in ("new", "use", "works", "profile"):
        from . import workspace
        getattr(workspace, cmd)(rest)
        return
    if cmd == "doctor":
        from . import doctor
        doctor.main(rest)
        return
    if cmd not in NO_WORKSPACE:
        from . import common
        common.need_workspace()
    if cmd == "seed":
        from . import workspace
        workspace.seed(rest)
    elif cmd == "init":
        from . import ingest
        ingest.main(rest)
    elif cmd == "probe":
        from . import probe
        probe.main(rest)
    elif cmd == "agents":
        from . import agents
        agents.main(rest)
    elif cmd == "run":
        from . import runner
        runner.main(rest)
    elif cmd == "backends":
        from . import backends
        backends.main(rest)
    elif cmd == "log":
        from . import sched
        sched.log(rest)
    elif cmd == "status":
        from . import sched
        sched.status(rest)
    elif cmd == "next":
        from . import sched
        sched.next_(rest)
    elif cmd == "check-page":
        from . import pagecheck
        pagecheck.main(rest)
    elif cmd == "outline":
        from . import merge
        merge.outline(rest)
    elif cmd == "merge":
        from . import merge
        merge.main(rest)
    elif cmd == "terms":
        from . import terms
        terms.main(rest)
    elif cmd == "freeze":
        from . import terms
        terms.freeze(rest)
    elif cmd == "brief":
        from . import terms
        terms.brief(rest)
    elif cmd == "gloss":
        from . import terms
        terms.gloss(rest)
    elif cmd == "check-unit":
        from . import qa
        qa.main(rest)
    elif cmd == "check-all":
        from . import qa
        qa.check_all(rest)
    elif cmd == "release":
        from . import sched
        sched.release(rest)
    elif cmd == "redo":
        from . import sched
        sched.redo(rest)
    elif cmd == "notes":
        from . import sched
        sched.notes(rest)
    elif cmd == "build":
        from . import build
        build.main(rest)
    elif cmd == "verify":
        from . import build
        build.verify(rest)
    elif cmd == "report":
        from . import sched
        sched.report(rest)
    elif cmd == "peek":
        from . import build
        build.peek(rest)
    elif cmd == "agent-model":
        from . import sched
        sched.agent_model(rest)
    elif cmd == "selftest":
        from . import selftest
        selftest.main(rest)
    else:
        print(f"unknown command '{cmd}'\n\n{HELP}")
        sys.exit(2)


if __name__ == "__main__":
    main()
