"""Before a push: prove that no text of any work is in the files git tracks.

Compares word n-grams of every tracked text file with the source and target units of every
workspace. Run from the repository root: python scripts/leakcheck.py [--n 8] [--skip WORK ...]. Exit 1 on overlap.
--skip leaves out a work made from the engine's own test text, such as a demo built from the selftest's scan."""
import pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
TEXT = {".md", ".py", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".toml", ".json", ".sh", ".cfg", ""}
ENGINE_TEXT = {"logs", "tmp"}  # folders under work/ that hold rendered prompts and worker logs, not the work's text


def grams(text, n):
    w = [x.lower() for x in WORD.findall(text)]
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""


COMMENT = re.compile(r"<!--.*?-->", re.S)
FIGLINE = re.compile(r"\[\[FIG\b.*?(?:cap=(.*?))?\]\]", re.S)


def work_text(path):
    """A workspace file without the engine's own markup: page and segment comments, figure syntax (captions stay)."""
    return FIGLINE.sub(lambda m: m.group(1) or "", COMMENT.sub(" ", read(path)))


def work_files(skip=()):
    roots = [p for p in (ROOT / "works").glob("*") if p.is_dir() and p.name not in skip] + [ROOT]
    for r in roots:
        for sub in ("src", "out", "work"):
            d = r / sub
            if d.is_dir():
                for f in d.rglob("*"):
                    if f.suffix in (".md", ".txt") and f.is_file() and not ENGINE_TEXT & set(f.relative_to(d).parts):
                        yield f


def main(argv):
    n = int(argv[argv.index("--n") + 1]) if "--n" in argv else 8
    skip = set()
    if "--skip" in argv:
        for a in argv[argv.index("--skip") + 1:]:
            if a.startswith("--"):
                break
            skip.add(a)
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    tracked = [ROOT / t for t in tracked if t and (ROOT / t).suffix in TEXT]
    protected, nfiles = set(), 0
    for f in work_files(skip):
        protected |= grams(work_text(f), n)
        nfiles += 1
    if not nfiles:
        print("LEAKCHECK: no workspace text found; nothing to compare")
        return 0
    bad = 0
    for f in tracked:
        hit = grams(read(f), n) & protected
        if hit:
            bad += 1
            print(f"LEAK {f.relative_to(ROOT)}: {len(hit)} shared {n}-word sequences")
    print(f"LEAKCHECK: {len(tracked)} tracked files against {nfiles} workspace files, {n}-word sequences: "
          + ("clean" if not bad else f"{bad} files overlap") + (f" (skipped: {' '.join(sorted(skip))})" if skip else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
