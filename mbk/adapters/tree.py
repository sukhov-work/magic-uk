"""A folder of Markdown files (content: docs). Each file becomes one or more pages, in path order,
with its text kept as written: front matter stays one block, images stay Markdown references.
state/pages.json records each page's file relative to the folder, so units and the build follow
the files. No transcribe stage and no witness."""
import pathlib, sys
from .. import common as C
from ..pagecheck import split_blocks
from . import accept, drop_stale, page_text, paginate, remember, unchanged
from .pandoc import decode

TYPES = ("tree",)
EXTS = (".md", ".markdown")


def files(root):
    """Markdown files under root in a stable order; hidden folders and files and node_modules are left out."""
    root = pathlib.Path(root)
    out = [f for f in root.rglob("*") if f.is_file() and f.suffix.lower() in EXTS and not skipped(root, f)]
    return sorted(out, key=lambda f: f.relative_to(root).as_posix())


def skipped(root, f):
    return any(x.startswith(".") or x == "node_modules" for x in f.relative_to(root).parts)


def detect(path):
    p = pathlib.Path(path)
    return p.is_dir() and bool(files(p))


def ingest(path, cf, force=False, spec=""):
    root = pathlib.Path(path)
    if not root.is_dir():
        sys.exit(f"ERROR: source_type tree needs a folder; {path} is a file")
    if unchanged(root, "tree", force):
        print(f"INIT OK: {root.name}/ was already read into {len(C.pages())} pages; ./mb init --force reads it again")
        return
    fs = files(root)
    if not fs:
        sys.exit(f"ERROR: {root} holds no Markdown files ({' '.join(EXTS)})")
    maxw = int(cf.get("page_max_words") or 2500)
    plist, rows, notes, words, n = [], [], [], 0, 0
    for f in fs:
        rel = f.relative_to(root).as_posix()
        text, why = decode(f.read_bytes())
        if why:
            notes.append(f"{rel}: {why}")
        blocks = split_blocks(text.replace("\r\n", "\n"), code=True)
        for k, part in enumerate(paginate(blocks, maxw) or [[]], 1):
            n += 1
            p = C.pid(n)
            (C.TRX / f"{p}.md").write_text(page_text(p, part), encoding="utf-8")
            w = sum(len(b.split()) for b in part)
            words += w
            plist.append({"id": p, "src": None, "paged": False, "via": "tree", "file": rel, "part": k, "words": w})
            rows.append(f"{p}\t{rel}\t{k}\t{w}\tdone")
    ids = [x["id"] for x in plist]
    drop_stale(ids)
    C.jsave(C.STATE / "pages.json", plist)
    (C.WORK / "pages.tsv").write_text("page\tfile\tpart\twords\thow\n" + "\n".join(rows) + "\n", encoding="utf-8")
    bad = accept(ids)
    if bad:
        sys.exit(f"ERROR: {len(bad)} pages written from {root.name}/ fail check-page: {' '.join(bad)}")
    remember(root, "tree")
    other = sum(1 for x in root.rglob("*") if x.is_file() and x.suffix.lower() not in EXTS and not skipped(root, x))
    print(f"INIT OK: tree {root.name}/ -> {len(fs)} Markdown files, {len(ids)} pages, {words} words; "
          "done at ingest, nothing to transcribe")
    if other:
        print(f"  note: {other} files in the folder are not Markdown; they are not read")
    for x in notes:
        print(f"  note: {x}")
    print("  next: ./mb status")
