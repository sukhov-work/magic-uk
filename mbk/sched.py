"""status / next / log / notes / report: the orchestrator's dashboard, work queue and log.
'next' hands out work and records a claim, so parallel workers never get the same item.
A claim also records the state of the unit when it was handed out, so status does not
count a unit as lost while a worker rewrites it. A claim expires 35 minutes after its file
was last touched (MB_CLAIM_SECONDS sets another expiry); ./mb run touches the claims of
the items it is running."""
import collections, fcntl, json, os, pathlib, re, sys, time
from . import common as C, terms, build, backends

STALE = float(os.environ.get("MB_CLAIM_SECONDS") or 35 * 60)
STAGES = ("transcribe", "translate", "edit", "review")
RESERVE = 12


def _claimed(name):
    f = C.CLAIMS / name
    return f.exists() and time.time() - f.stat().st_mtime < STALE


def _claim(name, state=()):
    C.CLAIMS.mkdir(parents=True, exist_ok=True)
    (C.CLAIMS / name).write_text(json.dumps({"t": time.time(), "state": list(state)}))


def refresh(stage, ids):
    """Keeps the claims of items still being worked on from expiring. Only the file's time changes: the state it
    recorded stays, and a claim that a passing check has ended is not made again."""
    for i in ids:
        try:
            os.utime(C.CLAIMS / (i if stage == "transcribe" else f"{i}.{stage}"))
        except FileNotFoundError:
            pass


def _busy(uid, phase):
    """A live claim of another stage on the unit: its file is being rewritten."""
    return any(_claimed(f"{uid}.{s}") for s in STAGES[1:] if s != phase)


def _held(uid):
    """(translated, edited, reviewed) as the unit stood when a live edit or review claim was taken on it."""
    st = (False, False, False)
    for ph in ("edit", "review"):
        if _claimed(f"{uid}.{ph}"):
            try:
                d = C.jload(C.CLAIMS / f"{uid}.{ph}")
            except ValueError:
                d = None
            had = d.get("state") if isinstance(d, dict) else None
            st = tuple(a or bool(b) for a, b in zip(st, had or (True, False, False)))
    return st


def _n(argv, default):
    return int(argv[argv.index("--n") + 1]) if "--n" in argv else default


def _unit_state(u):
    f = C.OUT / f"{u}.md"
    src = C.SRC / f"{u}.md"
    ok = C.is_ok(f) and src.exists() and C.jload(f.with_suffix(".ok"), {}).get("ssha") == C.sha(src)
    def flag(ext):
        d = C.jload(f.with_suffix("." + ext))
        return bool(ok and d and d.get("sha") == C.sha(f))
    return ok, flag("edited"), flag("reviewed")


def next_(argv):
    phase = argv[0] if argv else ""
    if phase not in STAGES:
        sys.exit("usage: ./mb next transcribe|translate|edit|review [--n N]")
    _installed_here()
    out, flying = take(phase, _n(argv, 1))
    for b in out:
        print(" ".join(b))
    if not out:
        why = f"{flying} items are still in flight" if flying else behind(phase)
        print(f"WAIT {why}" if why else "DONE")


def _installed_here():
    """Stops when ./mb agents last installed the role prompts for another work: workers started from them would
    read and write that work."""
    from .agents import install_dir
    f = install_dir() / ".work"
    other = f.read_text(encoding="utf-8").strip() if f.exists() else ""
    if other and pathlib.Path(other).expanduser().resolve() != C.WS.resolve():
        sys.exit(f"ERROR: the role prompts in {C.rel(f.parent)}/ were installed for the work at {other}, not for "
                 f"{C.WS}: workers started from them would act on that work. Run {C.mb_cmd()} agents and restart the "
                 "Claude Code session, or select that work.")


def _remaining(cf):
    """Minutes left of the budget; reading the clock does not start it."""
    c = C.jload(C.STATE / "clock.json")
    return float(cf["budget_minutes"]) - ((time.time() - c["t0"]) / 60 if c else 0.0)


def _edit_go(cf, us, tr, rem):
    """(runs, why) for the editor pass: editor_pass on or off decides; auto runs it while the time left covers it
    and the build reserve. us: the unit ids, tr: the translated ones, rem: minutes left."""
    from .merge import tri
    want = tri(cf["editor_pass"])
    if want != "auto":
        return want == "on", f"config editor_pass={want}"
    r_u = _rate([C.OUT / f"{u}.ok" for u in tr])
    per_unit = (1 / r_u) if r_u else 5.0 / max(1, int(cf["parallel"]))
    est = len(us) * per_unit * 0.6 if us else 0
    return rem - RESERVE >= est, f"need ~{est:.0f} min + {RESERVE} min build reserve, have {rem:.0f}"


def behind(phase):
    """Why a stage with nothing to hand out waits for an earlier one; '' when the stage has nothing left to do."""
    if phase == "transcribe":
        return "" if C.pages() else "no pages yet: ./mb init"
    us = [u["id"] for u in C.units()]
    if not us:
        return "no units yet: ./mb merge after the pages are done"
    if phase == "translate":
        return ""
    st = {u: _unit_state(u) for u in us}
    left = [u for u in us if not st[u][0]]
    if left:
        return f"{len(left)} units are not translated yet: {' '.join(left[:10])}"
    unedited = [u for u in us if not st[u][1]]
    if phase == "review" and unedited:
        cf = C.cfg()
        go, why = _edit_go(cf, us, us, _remaining(cf))
        if go:
            return f"{len(unedited)} units are not edited yet, and the editor pass runs ({why}): {' '.join(unedited[:10])}"
    return ""


def take(phase, n):
    """Claim up to n packets of a stage. -> (packets, items still in flight). A packet is a list of ids.
    While the editor pass runs, review takes only edited units."""
    cf = C.cfg()
    out, flying = [], 0
    if phase == "transcribe":
        size, figs = int(cf["pages_per_batch"]), int(cf["figs_per_batch"])
        load = {s["id"]: int(s.get("cands") or 0) for s in C.jload(C.WORK / "pages_stats.json", [])}
        todo = []
        for p in C.pages():
            if C.is_ok(C.TRX / f"{p}.md"):
                continue
            if _claimed(p):
                flying += 1
                continue
            todo.append(p)
        i = 0
        while i < len(todo) and len(out) < n:
            batch, w = [todo[i]], load.get(todo[i], 0)
            while len(batch) < size and i + 1 < len(todo) and int(todo[i + 1][1:]) == int(todo[i][1:]) + 1 \
                    and w + load.get(todo[i + 1], 0) <= figs:
                i += 1
                batch.append(todo[i])
                w += load.get(todo[i], 0)
            i += 1
            out.append(batch)
        for b in out:
            for p in b:
                _claim(p)
    elif phase in ("translate", "edit", "review"):
        limit = int(cf["words_per_packet"])
        us = C.units()
        cand, state = [], {u["id"]: _unit_state(u["id"]) for u in us}
        gate = phase == "review" and _edit_go(cf, list(state), [u for u, s in state.items() if s[0]], _remaining(cf))[0]
        for u in us:
            ok, ed, rv = state[u["id"]]
            want = (phase == "translate" and not ok) or (phase == "edit" and ok and not ed) or \
                (phase == "review" and ok and not rv and (ed or not gate))
            if not want:
                continue
            if _claimed(f"{u['id']}.{phase}") or _busy(u["id"], phase):
                flying += 1
                continue
            cand.append(u)
        i = 0
        while i < len(cand) and len(out) < n:
            pk, w = [cand[i]["id"]], cand[i]["words"]
            while i + 1 < len(cand) and w + cand[i + 1]["words"] <= limit and \
                    int(cand[i + 1]["id"][1:]) == int(cand[i]["id"][1:]) + 1:
                i += 1
                pk.append(cand[i]["id"])
                w += cand[i]["words"]
            i += 1
            out.append(pk)
        for pk in out:
            for u in pk:
                _claim(f"{u}.{phase}", state[u])
    return out, flying


def _rate(files):
    """Items per minute over the last 12 minutes (or overall if too few)."""
    ts = sorted(C.jload(f, {}).get("t", 0) for f in files)
    ts = [t for t in ts if t]
    if len(ts) < 2:
        return 0.0
    now = time.time()
    recent = [t for t in ts if now - t <= 12 * 60]
    if len(recent) >= 4:
        return len(recent) / 12.0
    span = (ts[-1] - ts[0]) / 60
    return (len(ts) - 1) / span if span > 0.5 else 0.0


def _hand_out(stage):
    """How a stage's work goes out: the engine runs it for the cli and api backends, else one subagent per line."""
    s = backends.role(backends.ROLE[stage])
    if s["backend"] in ("cli", "api"):
        return f"./mb run {stage}"
    return f"./mb next {stage} --n K  -> one {s['role']} subagent per printed line"


def status(argv):
    from .merge import tri
    cf = C.cfg()
    budget = float(cf["budget_minutes"])
    pages = C.pages()
    if "strategy" in (cf["human_gates"] or []) and not (C.STATE / "strategy.md").exists():
        print("STATUS phase=strategy")
        print("  next: " + ("write state/strategy.md for the run under way, or set human_gates: [] in profile.yaml"
                            if pages else "./mb probe ; write state/strategy.md ; set profile.yaml to match it ; "
                            "get the owner's confirmation ; then ./mb init"))
        return
    if not pages:
        print("STATUS phase=init")
        print("  next: ./mb probe ; then ./mb init")
        return
    el = max(0.0, C.elapsed_min())
    rem = budget - el
    tdone = [p for p in pages if C.is_ok(C.TRX / f"{p}.md")]
    susp = [p for p in tdone if C.jload(C.TRX / f"{p}.ok", {}).get("suspect")]
    us = [u["id"] for u in C.units()]
    st = {u: tuple(a or b for a, b in zip(_unit_state(u), _held(u))) for u in us}
    tr = [u for u in us if st[u][0]]
    ed = [u for u in us if st[u][1]]
    rv = [u for u in us if st[u][2]]
    lock = C.jload(C.STATE / "glossary.lock")
    frozen = bool(lock and C.GLOSSARY.exists() and lock.get("sha") == terms.gsha())
    outs = build.outputs(cf)
    built = bool(outs) and all(f.exists() for f in outs)
    stale_build = False
    made = [(C.OUT / f"{u}.md").stat().st_mtime for u in tr if (C.OUT / f"{u}.md").exists()]
    if built and made:
        stale_build = max(made) > min(f.stat().st_mtime for f in outs)
    r_t = _rate([C.TRX / f"{p}.ok" for p in tdone])
    r_u = _rate([C.OUT / f"{u}.ok" for u in tr])
    edit_go, why = _edit_go(cf, us, tr, rem)
    if len(tdone) < len(pages):
        phase = "transcribe"
        eta = (len(pages) - len(tdone)) / r_t if r_t else None
        target = 0.45 * budget
    elif not us:
        phase, eta, target = "merge", None, 0.5 * budget
    elif not frozen:
        phase, eta, target = "glossary", None, 0.5 * budget
    elif len(tr) < len(us):
        phase = "translate"
        eta = (len(us) - len(tr)) / r_u if r_u else None
        target = 0.85 * budget
    elif edit_go and len(ed) < len(us):
        phase = "edit"
        eta, target = None, budget - RESERVE
    elif tri(cf["accuracy_pass"]) != "off" and len(rv) < len(us) and rem > RESERVE + 10:
        phase, eta, target = "review", None, budget - RESERVE
    elif not built or stale_build:
        phase, eta, target = "build", None, budget
    else:
        phase, eta, target = "done", None, budget
    print(f"STATUS elapsed={el:.0f}m remaining={rem:.0f}m budget={budget:.0f}m phase={phase} "
          f"pages={len(tdone)}/{len(pages)} units={len(tr)}/{len(us)} edited={len(ed)}/{len(us)} "
          f"reviewed={len(rv)}/{len(us)} glossary={'frozen' if frozen else 'open'} built={'yes' if built and not stale_build else 'no'}")
    if eta is not None:
        late = el + eta > target
        print(f"  rate: {r_t if phase == 'transcribe' else r_u:.2f} items/min; phase ETA {eta:.0f} min; "
              f"phase target is minute {target:.0f}: {'BEHIND, raise parallel or drop optional passes' if late else 'on track'}")
    if us:
        print(f"  editor pass: {'GO' if edit_go else 'SKIP'} ({why})")
    if susp:
        print(f"  suspect pages (low agreement with the witness): {' '.join(susp[:25])}")
    if rem < RESERVE and phase not in ("build", "done"):
        print("  OVER BUDGET: finish the mandatory phases only (transcribe, translate, build); skip edit and review")
    hints = {"merge": "./mb outline ; fix heading levels if needed ; ./mb merge ; ./mb terms",
             "glossary": "write state/brief.md, complete glossary/glossary.csv, then ./mb freeze",
             "build": "./mb check-all ; ./mb build ; ./mb verify ; ./mb report",
             "done": "./mb verify ; ./mb report"}
    print(f"  next: {hints.get(phase) or _hand_out(phase)}")


def log(argv):
    """./mb log TEXT: one dated line in state/decisions.md. ./mb log --count NAME [N]: add N to a counter."""
    if argv[:1] == ["--count"]:
        return _count(argv[1:])
    text = " ".join(" ".join(argv).split())
    if not text:
        sys.exit("usage: ./mb log TEXT | ./mb log --count NAME [N]")
    c = C.jload(C.STATE / "clock.json")  # read only: a log line must not start the run clock
    line = f"- [minute {(time.time() - c['t0']) / 60 if c else 0:.0f}, {time.strftime('%H:%M')}] {text}"
    f = C.STATE / "decisions.md"
    C.STATE.mkdir(parents=True, exist_ok=True)
    gap = f.exists() and f.stat().st_size > 0 and not f.read_text(encoding="utf-8").endswith("\n")
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(("\n" if gap else "") + line + "\n")
    print(line)


def _count(argv):
    if not argv or not re.fullmatch(r"[\w.-]+", argv[0]) or (len(argv) > 1 and not re.fullmatch(r"-?\d+", argv[1])):
        sys.exit("usage: ./mb log --count NAME [N]")
    name, n = argv[0], int(argv[1]) if len(argv) > 1 else 1
    C.STATE.mkdir(parents=True, exist_ok=True)
    with open(C.STATE / "counters.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = C.jload(C.STATE / "counters.json", {})
        d[name] = int(d.get(name, 0)) + n
        C.jsave(C.STATE / "counters.json", d)
    print(f"COUNTER {name}={d[name]}")


def notes(argv):
    """Aggregate translator notes: TERM lines grouped by source term, then free-form notes."""
    d = C.NOTES
    termsd, other = collections.defaultdict(lambda: collections.defaultdict(list)), []
    for f in sorted(d.glob("u*.md"), key=lambda f: id_order(f.stem)) if d.exists() else []:
        for line in f.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^TERM\t(.+?)\t(.+?)\s*$", line)
            if m:
                termsd[m.group(1).strip().lower()][m.group(2).strip()].append(f.stem)
            elif line.strip():
                other.append(f"{f.stem}: {line.strip()}")
    if termsd:
        print("TERMS NOT IN GLOSSARY (as rendered by translators):")
        for term, v in sorted(termsd.items()):
            flag = "  <-- CONFLICT" if len(v) > 1 else ""
            print(f"  {term}: " + "; ".join(f"«{t}» in {' '.join(us)}" for t, us in v.items()) + flag)
    if other:
        print("NOTES:")
        for o in other:
            print("  " + o)
    if not termsd and not other:
        print("no notes")
    return termsd, other


def id_order(i):
    """Sort key of an item id: u1000 after u999."""
    return len(i), i


def _part(L, title, items):
    L += ["", title, ""] + (list(items) or ["none"])


def _skipped(pages):
    """(page, reason) of each page a transcriber marked [[SKIP reason]]."""
    from .pagecheck import SKIP, parse_page
    out = []
    for p in pages:
        f = C.TRX / f"{p}.md"
        for b in parse_page(f)[1] if f.exists() else []:
            if SKIP.match(b):
                out.append((p, b[len("[[SKIP"):-2].strip(" |:") or "no reason given"))
    return out


def _waived(us):
    """(waivers in force, waivers not honoured) as report lines: unit, code, segment, reason."""
    from . import checks, qa
    held, refused = [], []
    for u in us:
        for (code, seg), why in qa.waivers(u["id"]).items():
            (refused if code in checks.NO_WAIVER else held).append(f"- {u['id']} {code} {seg}: {why or 'no reason given'}")
    return held, refused


def _item(x):
    return ", ".join(f"{k}={v}" for k, v in x.items()) if isinstance(x, dict) else str(x)


def _illegible(us):
    """Units whose source or target holds an illegible-spot marker: the target pack's word or the generic one."""
    import yaml
    g = yaml.safe_load((C.PACKS / "lang" / "_generic" / "typography.yaml").read_text(encoding="utf-8")) or {}
    words = {w for w in (C.typography().get("illegible"), g.get("illegible")) if w}
    if not words:
        return []
    rx = re.compile(r"\[(?:" + "|".join(map(re.escape, words)) + ")", re.I)
    return [u["id"] for u in us if any(f.exists() and rx.search(f.read_text(encoding="utf-8"))
                                       for f in (C.SRC / f"{u['id']}.md", C.OUT / f"{u['id']}.md"))]


def _runs():
    """Calls and tokens per role, model and effort, from state/run_log.jsonl (written by ./mb run). The model is
    the one the vendor reported serving the call, else the one the call asked for."""
    agg = collections.defaultdict(lambda: [0, 0, 0])
    for line in (C.STATE / "run_log.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        model = ", ".join(map(str, o.get("served_by") or [])) or str(o.get("model") or "?")
        a = agg[(str(o.get("role") or "?"), model, str(o.get("effort") or "-"))]
        a[0] += 1
        a[1] += int(o.get("tokens_in") or 0)
        a[2] += int(o.get("tokens_out") or 0)
    return ["| Role | Model | Effort | Calls | Input tokens | Output tokens |", "|---|---|---|---:|---:|---:|"] + \
        [f"| {r} | {m} | {e} | {n} | {i} | {o} |" for (r, m, e), (n, i, o) in sorted(agg.items())]


def report(argv):
    cf = C.cfg()
    pages = C.pages()
    us = C.units()
    L = [f"# Run report: {cf['title']}", ""]
    L.append(f"- Elapsed: {C.elapsed_min():.0f} min of a {cf['budget_minutes']} min budget")
    oks = [C.jload(C.TRX / f"{p}.ok", {}) for p in pages]
    L.append(f"- Pages: {len(pages)}; done {sum(bool(o) for o in oks)}; figures {sum(o.get('nfig', 0) for o in oks)}")
    st = [_unit_state(u["id"]) for u in us]
    L.append(f"- Units: {len(us)}; translated {sum(s[0] for s in st)}; edited {sum(s[1] for s in st)}; reviewed {sum(s[2] for s in st)}")
    L.append(f"- Source words: {sum(u['words'] for u in us)}")
    q = C.jload(C.BUILD / "qa_summary.json", {})
    ids = lambda xs: [" ".join(xs)] if xs else []
    L += ["", "## Flags raised by workers and checks"]
    _part(L, "### Pages that disagree with the witness", ids([p for p, o in zip(pages, oks) if o.get("suspect")]))
    _part(L, "### Pages a transcriber marked for their figures",
          [f"- {p}: " + "; ".join(_item(x) for x in o["flags"]) for p, o in zip(pages, oks) if o.get("flags")])
    _part(L, "### Pages left out ([[SKIP]])", [f"- {p}: {why}" for p, why in _skipped(pages)])
    _part(L, "### Units with illegible spots", ids(_illegible(us)))
    _part(L, "### Units not edited", ids([u["id"] for u, s in zip(us, st) if not s[1]]))
    _part(L, "### Units not reviewed", ids([u["id"] for u, s in zip(us, st) if not s[2]]))
    _part(L, "### Units still failing the checks", ids(q.get("units_with_errors") or []))
    held, refused = _waived(us)
    _part(L, "### Waivers in force", held)
    if refused:
        _part(L, "### Waivers not honoured (structure is never waived)", refused)
    broken = q.get("broken_checks") or []
    _part(L, "### Checks reported broken (waived in too many units)",
          [f"- {k}: {_item(v)}" for k, v in broken.items()] if isinstance(broken, dict) else [f"- {_item(x)}" for x in broken])
    _part(L, "### Term variants", [f"- {v['term']}: mostly «{v['main']}», minority {json.dumps(v['minority'], ensure_ascii=False)}"
                                   for v in q.get("variants", [])])
    L += ["", "### Coined terms used in this work (glossary conf=low)", ""]
    bookf = C.SRC / "book.md"
    book = bookf.read_text(encoding="utf-8") if bookf.exists() else ""
    low = [r for r in C.glossary() if r["conf"] == "low" and terms.finder(r)(book)]
    L += [f"- {r['source'][0]} → {r['target']}" + (f" (alternatives: {', '.join(r['alts'])})" if r["alts"] else "") for r in low] or ["none"]
    L += ["", "## Automatic checks after the last check-all", ""]
    L += [f"- {k}: {v}" for k, v in q.get("counts", {}).items()] or (
        [f"0 issues in {q['units']} units"] if "units" in q else ["(run ./mb check-all)"])
    L += ["", "## Translator and editor notes (wordplay adaptations, judgment calls)", ""]
    d = C.NOTES
    any_notes = False
    for f in sorted(d.glob("u*.md"), key=lambda f: id_order(f.stem)) if d.exists() else []:
        txt = f.read_text(encoding="utf-8").strip()
        if txt:
            any_notes = True
            L += [f"### {f.stem}", "", txt, ""]
    if not any_notes:
        L.append("none")
    _part(L, "## Counters", [f"- {k}: {v}" for k, v in sorted(C.jload(C.STATE / "counters.json", {}).items())])
    if (C.STATE / "run_log.jsonl").exists():
        _part(L, "## Models and effort each role ran on (state/run_log.jsonl)", _runs())
    dec = C.STATE / "decisions.md"
    if dec.exists():
        L += ["", "## Orchestrator decisions", "", dec.read_text(encoding="utf-8").strip()]
    C.BUILD.mkdir(exist_ok=True)
    (C.BUILD / "REPORT.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("REPORT -> build/REPORT.md")


def release(argv):
    """Give claimed items back to the queue (a subagent failed or was stopped)."""
    n = 0
    for a in argv:
        for f in set(C.CLAIMS.glob(a)) | set(C.CLAIMS.glob(a + ".*")):
            f.unlink(missing_ok=True)
            n += 1
    print(f"released {n} claims")


def _adapter_page(p, info):
    """A page an adapter wrote from the source's own text: it has no page image, so no transcriber can redo it."""
    return info.get(p, {}).get("via", "transcribe") != "transcribe" and not (C.CLEAN / f"{p}.jpg").exists()


def _not_redone(p, info):
    return (f"NOT REDONE {p}: the adapter wrote it from the source's own text ({info[p]['via']}) and there is no page "
            f"image for a transcriber. Edit {C.rel(C.TRX / (p + '.md'))} and run ./mb check-page {p}, "
            "or read the source again with ./mb init --force")


MARK = {"translate": "ok", "edit": "edited", "review": "reviewed"}


def direct(stage, ids):
    """./mb run STAGE --ids: exactly these items, whatever their markers say, in packets of at most pages_per_batch
    pages or words_per_packet words. Stops on an item the stage cannot take: unknown, an adapter's page, a unit not
    translated yet, or claimed."""
    cf = C.cfg()
    ids = list(dict.fromkeys(ids))
    if stage == "transcribe":
        info = {x["id"]: x for x in C.jload(C.STATE / "pages.json", [])}
        bad = [f"{p}: no such page" for p in ids if p not in info] + \
              [_not_redone(p, info) for p in ids if p in info and _adapter_page(p, info)] + \
              [f"{p}: claimed by another worker (./mb release {p} if it is gone)" for p in ids if _claimed(p)]
        weight, limit = {p: 1 for p in ids}, int(cf["pages_per_batch"])
    else:
        us = {u["id"]: u for u in C.units()}
        bad = [f"{u}: no such unit" for u in ids if u not in us] + \
              [f"{u}: not translated yet; ./mb run translate --ids {u} first" for u in ids
               if u in us and stage != "translate" and not _unit_state(u)[0]] + \
              [f"{u}: claimed by another worker (./mb release {u} if it is gone)" for u in ids
               if u in us and (_claimed(f"{u}.{stage}") or _busy(u, stage))]
        weight, limit = {u: us[u]["words"] for u in ids if u in us}, int(cf["words_per_packet"])
    if bad:
        sys.exit("ERROR: ./mb run " + stage + " --ids cannot take these items:\n  " + "\n  ".join(bad))
    out, w = [], 0
    for i in ids:
        if out and w + weight[i] <= limit:
            out[-1].append(i)
            w += weight[i]
        else:
            out.append([i])
            w = weight[i]
    return out


def hold(stage, ids):
    """Claims directed items and clears their marker of this stage, so the marker the worker leaves decides."""
    for i in ids:
        if stage == "transcribe":
            _claim(i)
            (C.TRX / f"{i}.ok").unlink(missing_ok=True)
        else:
            _claim(f"{i}.{stage}", _unit_state(i))
            (C.OUT / f"{i}.{MARK[stage]}").unlink(missing_ok=True)


def redo(argv):
    """Force items to be done again. A page loses its done-marker (its file stays for the transcriber). A unit's
    translation, with its markers, waivers and notes, moves to out/<lang>/stale/, so the unit is translated afresh;
    --keep leaves the file and clears only the markers, for a repair. A page an adapter wrote from the source's own
    text has no page image, so no transcriber can redo it; it keeps its marker."""
    from .merge import set_aside, unit_files
    info = {x["id"]: x for x in C.jload(C.STATE / "pages.json", [])}
    units = [a for a in argv if re.fullmatch(r"u\d{3,}", a)]
    moved = [] if "--keep" in argv else [u for u in units if any(f.exists() for f, _ in unit_files(u))]
    n, kept, fs = 0, [], []
    for a in argv:
        if re.fullmatch(r"p\d{4,}", a):
            if _adapter_page(a, info):
                kept.append(a)
                continue
            fs.append(C.TRX / f"{a}.ok")
        elif a in units and "--keep" in argv:
            fs += [C.OUT / f"{a}.{e}" for e in MARK.values()]
    for f in fs:
        if f.exists():
            f.unlink()
            n += 1
    if fs or not moved:
        print(f"cleared {n} markers; './mb next ...' will hand these items out again")
    if moved:
        box = set_aside(C.OUT, [x for u in moved for x in unit_files(u)])
        print(f"moved the translations of {len(moved)} units to {C.rel(box)}: {' '.join(moved)} will be translated "
              "again ('./mb redo --keep' clears only the markers, for a repair)")
    for p in kept:
        print(_not_redone(p, info))
    if kept:
        sys.exit(1)


def agent_model(argv):
    """Which model and effort a subagent really ran on, read from its transcript (no text of the work is printed)."""
    import pathlib
    if not argv:
        sys.exit("usage: ./mb agent-model TRANSCRIPT [TRANSCRIPT ...]   (the output-file path from a completion notice)")
    for a in argv:
        seen = collections.Counter()
        for line in pathlib.Path(a).read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("type") == "api-request":
                p = o.get("params") or {}
                seen[(str(p.get("model")), str((p.get("output_config") or {}).get("effort")))] += 1
        name = pathlib.Path(a).name
        if not seen:
            print(f"AGENT MODEL unknown ({name}: no request records)")
        for (model, effort), k in seen.most_common():
            print(f"AGENT MODEL {model} effort={effort} requests={k} ({name})")
