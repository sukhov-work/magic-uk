"""./mb run STAGE: run a stage with the cli or api backend, without an orchestrating session.
Packets come from sched.take, or with --ids from exactly the items named (sched.direct), with an optional --note
line for the worker; a packet's item is done when its marker says so, whatever the worker printed.
The claims of the items running are touched on every poll, so a long packet keeps them.
A packet with items left over gives them back to the queue and they are tried once more; after that they are
listed as failed. Interrupting is safe: claims are given back, and the next run picks up where this one stopped."""
import collections, contextlib, io, os, queue, signal, subprocess, sys, threading, time
from . import common as C, sched, terms
from . import backends as B

POLL = min(5, sched.STALE / 6)
PROGRESS = 60


def _opt(argv, name, default):
    return int(argv[argv.index(name) + 1]) if name in argv and argv.index(name) + 1 < len(argv) else default


def _ids(argv):
    """The ids after --ids, up to the next option; None without --ids."""
    if "--ids" not in argv:
        return None
    rest = argv[argv.index("--ids") + 1:]
    return rest[:next((k for k, a in enumerate(rest) if a.startswith("--")), len(rest))]


def _release(ids):
    if ids:
        with contextlib.redirect_stdout(io.StringIO()):
            sched.release(sorted(ids, key=sched.id_order))


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _ready(stage):
    if stage == "transcribe" and not C.pages():
        sys.exit("ERROR: no pages yet; run ./mb init first")
    if stage != "transcribe" and not C.units():
        sys.exit("ERROR: no units yet; run ./mb merge first")
    if stage == "translate":
        lock = C.jload(C.STATE / "glossary.lock")
        if not (C.GLOSSARY.exists() and lock and lock.get("sha") == terms.gsha()):
            sys.exit("ERROR: the glossary is not frozen; run ./mb freeze first")


class Run:
    def __init__(self, stage, s, n, limit, note=""):
        from .backends import api, cli
        self.stage, self.s, self.n, self.limit, self.note = stage, s, n, limit, note
        self.work = cli.run if s["backend"] == "cli" else api.run
        self.pending = None  # packets of a directed run (--ids)
        self.q = queue.Queue()
        self.running = {}
        self.tries = collections.Counter()
        self.done, self.failed, self.retry, self.notes = [], [], set(), {}
        self.started = 0
        self.t0 = self.shown = time.time()
        self.lockf = C.STATE / f"run.{stage}.json"

    def busy(self):
        return {i for ids in self.running.values() for i in ids}

    def held(self):
        return [i for i in self.busy() | set(self.failed) if not B.done(self.stage, i)]

    def lock(self):
        d = C.jload(self.lockf)
        if d and d.get("pid") != os.getpid():
            if _alive(int(d["pid"])):
                sys.exit(f"ERROR: ./mb run {self.stage} is already running (pid {d['pid']}). "
                         f"If that process is gone, delete {C.rel(self.lockf)}.")
            for i in d.get("ids", []):
                self.settle(i)
            stale = [i for i in d.get("ids", []) if not B.done(self.stage, i)]
            _release(stale)
            if stale:
                print(f"RUN {self.stage}: gave back {len(stale)} claims left by an interrupted run (pid {d['pid']})")
        self.save()

    def save(self):
        C.jsave(self.lockf, {"pid": os.getpid(), "stage": self.stage,
                             "ids": sorted(self.busy() | set(self.failed), key=sched.id_order)})

    def loop(self):
        while True:
            free, started, foreign = self.n - len(self.running), False, 0
            can = not self.limit or self.started < self.limit or bool(self.retry)
            if free > 0 and can:
                packets, flying = self.take(free)
                for pk in packets:
                    started |= self.start(pk)
                foreign = max(0, flying - len(self.held()))
                if self.limit and self.started >= self.limit and packets and not started:
                    self.retry.clear()
            if not self.running and not started:
                if not foreign:
                    return
                self.progress(f"waiting for {foreign} items claimed elsewhere")
                time.sleep(POLL)
                continue
            self.collect()
            self.progress()

    def take(self, n):
        """Up to n packets: the queue's own for a directed run, its retries as one packet, else sched.take."""
        if self.pending is None:
            return sched.take(self.stage, n)
        queued = {i for pk in self.pending for i in pk}
        again = sorted(self.retry - self.busy() - queued, key=sched.id_order)
        if again:
            self.pending.append(again)
        out, self.pending = self.pending[:n], self.pending[n:]
        return out, 0

    def start(self, pk):
        ids = [i for i in pk if i not in self.busy() and i not in self.failed]
        if self.limit and self.started >= self.limit:
            _release([i for i in ids if i not in self.retry])
            ids = [i for i in ids if i in self.retry]
        if not ids:
            return False
        if self.pending is not None:
            sched.hold(self.stage, ids)
        if any(i not in self.retry for i in ids):
            self.started += 1
        for i in ids:
            self.tries[i] += 1
            self.retry.discard(i)
            if self.stage in ("edit", "review"):
                f = self.snap(i)
                f.parent.mkdir(parents=True, exist_ok=True)
                f.with_name(f.name + ".tmp").write_bytes((C.OUT / f"{i}.md").read_bytes())
                f.with_name(f.name + ".tmp").replace(f)
        key = " ".join(ids)
        self.running[key] = ids
        self.save()
        threading.Thread(target=self.work_one, args=(key, ids), daemon=True).start()
        return True

    def work_one(self, key, ids):
        try:
            note = self.work(self.stage, ids, self.s, self.note)
        except Exception as e:
            note = f"{type(e).__name__}: {e}"
        except SystemExit as e:
            note = str(e)
        self.q.put((key, note))

    def collect(self):
        sched.refresh(self.stage, self.busy())
        try:
            key, note = self.q.get(timeout=POLL)
        except queue.Empty:
            return
        ids = self.running.pop(key)
        for i in ids:
            self.settle(i)
            if B.done(self.stage, i):
                self.done.append(i)
                continue
            self.notes[i] = note or "the worker ended without passing the check"
            if self.tries[i] < 2:
                self.retry.add(i)
            else:
                self.failed.append(i)
        _release([i for i in ids if i in self.retry])
        self.save()

    def snap(self, u):
        return C.WORK / "snap" / f"{u}.{self.stage}.md"

    def settle(self, u):
        """An edit or review that ended without passing its check leaves the unit untranslated; the file it started
        from comes back. The copy is on disk, so a run killed outright is settled by the next one."""
        f = self.snap(u)
        if not f.exists():
            return
        if not B.done(self.stage, u) and not B.done("translate", u):
            tmp = C.OUT / f"{u}.md.tmp"
            tmp.write_bytes(f.read_bytes())
            tmp.replace(C.OUT / f"{u}.md")
            env = dict(os.environ, MB_WORK=str(C.WS))
            subprocess.run([sys.executable, "-m", "mbk", "check-unit", u, "--quiet"], cwd=str(C.ENGINE), env=env,
                           capture_output=True)
        f.unlink(missing_ok=True)

    def progress(self, extra=""):
        if time.time() - self.shown < PROGRESS:
            return
        self.shown = time.time()
        busy = sorted(self.busy(), key=sched.id_order)
        print(f"RUN {self.stage}: minute {self.minutes():.0f} done={len(self.done)} failed={len(self.failed)} "
              f"running={len(busy)}" + (f" ({' '.join(busy[:8])}{' …' if len(busy) > 8 else ''})" if busy else "")
              + (f" retry={len(self.retry)}" if self.retry else "") + (f"; {extra}" if extra else ""), flush=True)

    def minutes(self):
        return (time.time() - self.t0) / 60

    def finish(self, interrupted=False):
        for i in self.busy():
            self.settle(i)
        left = sorted((i for i in self.retry if not B.done(self.stage, i)), key=sched.id_order)
        failed = sorted(set(self.failed) | set(left), key=sched.id_order)
        _release(set(failed) | self.busy())
        self.lockf.unlink(missing_ok=True)
        for i in failed:
            print(f"  {i}: {self.notes.get(i, 'not retried')}")
        why = sched.behind(self.stage) if not (self.started or interrupted) and self.pending is None else ""
        if why:
            print(f"RUN {self.stage}: nothing to run yet: {why}")
        tail = f" ({' '.join(failed)})" if failed else ""
        print(f"RUN {self.stage}: done={len(self.done)} failed={len(failed)}{tail} minutes={self.minutes():.0f}"
              + (" interrupted; run it again to continue" if interrupted else ""), flush=True)
        return failed


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def main(argv):
    stage = argv[0] if argv else ""
    ids = _ids(argv)
    k = argv.index("--note") + 1 if "--note" in argv else 0
    note = " ".join(argv[k].split()) if 0 < k < len(argv) else ""
    if stage not in B.STAGES or ids == [] or ("--note" in argv and (not note or ids is None)):
        sys.exit("usage: ./mb run transcribe|translate|edit|review [--n N] [--limit K] [--ids ID ... [--note TEXT]]\n"
                 "  --note adds one line to the worker's message and goes only with --ids")
    cf = C.cfg()
    n, limit = max(1, _opt(argv, "--n", int(cf["parallel"]))), max(0, _opt(argv, "--limit", 0))
    s = B.role(B.ROLE[stage])
    if s["backend"] == "claude-code":
        print(f"RUN {stage}: role {s['role']} uses the claude-code backend, which this command does not run. "
              f"Delegate from a Claude Code session: ./mb next {stage} --n K, then one {s['role']} subagent per "
              f"printed line. To run here instead, set backend: cli or api for the role in profile.yaml "
              f"(./mb backends shows every role).")
        sys.exit(2)
    ok, why = B.usable(s)
    if not ok:
        sys.exit(f"ERROR: role {s['role']} ({s['backend']}, {s['provider'] or 'custom'}) cannot run: {why}")
    _ready(stage)
    packets = sched.direct(stage, ids) if ids else None
    B.prompt(s["role"], "agentic" if s["backend"] == "cli" else "api")
    C.ensure_dirs()
    r = Run(stage, s, n, limit, note)
    r.lock()
    r.pending = packets
    print(f"RUN {stage}: {s['role']} on {s['backend']}/{s['provider'] or 'custom'} model={s['model'] or '-'} "
          f"effort={s['effort'] or '-'}, {n} packets at a time" + (f", at most {limit} packets" if limit else "")
          + (f"; directed: {' '.join(i for pk in packets for i in pk)}" if packets else ""), flush=True)
    signal.signal(signal.SIGTERM, _interrupt)
    try:
        r.loop()
    except KeyboardInterrupt:
        from .backends import cli
        cli.kill_all()
        r.finish(interrupted=True)
        sys.exit(130)
    sys.exit(1 if r.finish() else 0)
