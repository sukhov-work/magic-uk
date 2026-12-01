"""check-unit / check-all: mechanical checks that replace a human proofreader's first pass.
The checks live in mbk/checks/ and in the packs; this module runs them, applies waivers and
reports. A waiver never silences structure (checks.NO_WAIVER). check-all also reports a check
waived in at least three units and in more than a third of them as broken."""
import collections, csv, re, sys
from . import checks, common as C, terms


def _blacklist():
    out = []
    for bl in C.blacklist_files():
        with open(bl, encoding="utf-8") as f:
            for i, line in enumerate(f):
                line = line.rstrip("\n")
                if i == 0 or not line.strip() or line.startswith("#"):
                    continue
                a = line.split("\t")
                if len(a) == 4:
                    out.append((re.compile(a[0], re.I), a[1], a[2], a[3].strip().upper()))
    return out


def _dnt():
    """Text of dnt.txt: words allowed to stay in the source script."""
    return C.DNT.read_text(encoding="utf-8") if C.DNT.exists() else ""


def waivers(uid):
    """(code, segment) -> reason of each line of the unit's .waive file, honoured or not."""
    f = C.OUT / f"{uid}.waive"
    out = {}
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            a = line.split("\t")
            if len(a) >= 2:
                out[(a[0].strip(), a[1].strip())] = "\t".join(a[2:]).strip()
    return out


def check_unit(uid, G=None, BL=None, DNT=None, waived=None):
    """-> list of (severity, code, seg, detail), plus usage Counter per glossary key.
    `waived`, when given, receives the codes the unit's waivers silenced."""
    G = G or C.glossary()
    BL = BL if BL is not None else _blacklist()
    DNT = DNT if DNT is not None else _dnt()
    tgt = C.OUT / f"{uid}.md"
    if not tgt.exists():
        return [("ERROR", "NO_TARGET", uid, f"{C.rel(tgt)} does not exist")], collections.defaultdict(collections.Counter)
    u = checks.Unit(uid, C.segments(C.SRC / f"{uid}.md", True), C.segments(tgt, True), G, BL, DNT)
    wv, issues = waivers(uid), []
    for i in checks.run(u):
        if i[1] not in checks.NO_WAIVER and ((i[1], i[2]) in wv or (i[1], "*") in wv):
            if waived is not None:
                waived.add(i[1])
        else:
            issues.append(i)
    return issues, u.usage


def main(argv):
    us = [u["id"] for u in C.units()]
    ids = us if "--all" in argv else [a for a in argv if re.fullmatch(r"u\d{3,}", a)]
    quiet = "--quiet" in argv
    if not ids:
        sys.exit("usage: ./mb check-unit u001 [u002 ...] [--edited|--reviewed] | --all")
    G, BL, DNT = C.glossary(), _blacklist(), _dnt()
    gs = terms.gsha()
    stages = [ph for ph, flag in (("edit", "--edited"), ("review", "--reviewed")) if flag in argv] or ["translate"]
    ends = [] if "--all" in argv else stages  # --all looks at units that other workers may hold
    structure = ", ".join(c for c in checks.NO_WAIVER if c != "NO_TARGET")
    bad = 0
    for uid in ids:
        issues, _ = check_unit(uid, G, BL, DNT)
        errs = [i for i in issues if i[0] == "ERROR"]
        warns = [i for i in issues if i[0] == "WARN"]
        fixed = sorted({c for c, _ in waivers(uid) if c in checks.NO_WAIVER})
        if not quiet:
            for sev, code, seg, detail in issues:
                print(f"{sev:5} {code:15} {seg}  {detail}")
            if fixed:
                print(f"note  {uid}.waive: the waiver for {', '.join(fixed)} is not honoured; structure is never waived")
        tgt = C.OUT / f"{uid}.md"
        if errs:
            bad += 1
            tgt.with_suffix(".ok").unlink(missing_ok=True)  # a failing unit goes back to the queue
            print(f"FAILED {uid}: {len(errs)} errors, {len(warns)} warnings. Fix every ERROR. "
                  f"A false alarm can be waived with a line in {C.rel(tgt.with_suffix('.waive'))}: CODE<TAB>segment-id<TAB>reason "
                  f"({structure} are never waived)")
            continue
        C.mark_ok(tgt, gsha=gs, ssha=C.sha(C.SRC / f"{uid}.md"), warns=len(warns))
        for flag in ("edited", "reviewed"):
            if "--" + flag in argv:
                C.jsave(tgt.with_suffix("." + flag), {"sha": C.sha(tgt)})
        if "--reviewed" in argv and tgt.with_suffix(".edited").exists():
            # a reviewer's fix must not send the unit back to the editor, who works without the source
            C.jsave(tgt.with_suffix(".edited"), {"sha": C.sha(tgt)})
        for ph in ends:
            (C.CLAIMS / f"{uid}.{ph}").unlink(missing_ok=True)
        print(f"ok {uid}: 0 errors, {len(warns)} warnings")
    sys.exit(1 if bad else 0)


def check_all(argv):
    us = C.units()
    G, BL, DNT = C.glossary(), _blacklist(), _dnt()
    codes, total_usage, bad_units, rows = collections.Counter(), collections.defaultdict(collections.Counter), [], []
    where = collections.defaultdict(lambda: collections.defaultdict(list))
    waived = collections.Counter()
    for u in us:
        silenced = set()
        issues, usage = check_unit(u["id"], G, BL, DNT, silenced)
        waived.update(silenced)
        for sev, code, seg, detail in issues:
            codes[(sev, code)] += 1
            rows.append((sev, code, seg, detail))
        if any(i[0] == "ERROR" for i in issues):
            bad_units.append(u["id"])
        for k, c in usage.items():
            total_usage[k].update(c)
            for v in c:
                where[k][v].append(u["id"])
    variants = []
    for k, c in sorted(total_usage.items()):
        if len(c) > 1:
            main_v, n = c.most_common(1)[0]
            tot = sum(c.values())
            minority = {v: x for v, x in c.items() if v != main_v and x / tot < 0.25}
            if minority:
                variants.append((k, main_v, n, {v: (x, where[k][v][:8]) for v, x in minority.items()}))
    broken = sorted(c for c, n in waived.items() if n >= 3 and n > len(us) / 3)
    C.BUILD.mkdir(exist_ok=True)
    with open(C.BUILD / "qa_issues.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["severity", "code", "segment", "detail"])
        w.writerows(rows)
    C.jsave(C.BUILD / "qa_summary.json", {
        "units": len(us), "units_with_errors": bad_units,
        "counts": {f"{s} {c}": n for (s, c), n in sorted(codes.items())},
        "variants": [{"term": k, "main": m, "n": n, "minority": mi} for k, m, n, mi in variants],
        "broken_checks": broken})
    print(f"CHECK-ALL: {len(us)} units, {len(bad_units)} with errors" + (f": {' '.join(bad_units[:30])}" if bad_units else ""))
    for (sev, code), n in sorted(codes.items()):
        print(f"  {sev:5} {code:15} {n}")
    for c in broken:
        print(f"BROKEN CHECK {c}: waived in {waived[c]} of {len(us)} units; the check does not fit this work, fix it instead of waiving")
    if variants:
        print("TERM VARIANTS (same source term rendered differently; unify the minority uses or accept them):")
        for k, m, n, mi in variants:
            print(f"  {k}: mostly «{m}» ({n}x); " + "; ".join(f"«{v}» {x}x in {' '.join(u)}" for v, (x, u) in mi.items()))
    print("  details: build/qa_issues.tsv")
    sys.exit(1 if bad_units else 0)
