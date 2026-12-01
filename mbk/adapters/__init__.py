"""Source adapters: each turns one input format into page files (work/<src>/pNNNN.md) and
state/pages.json. A module exposes TYPES, detect(path) -> bool and ingest(path, cf, force, spec).
auto asks each detect in the order of MODULES; the first that says yes reads the source."""
import importlib, pathlib, re, sys
from .. import common as C

MODULES = ("tree", "pandoc", "text_pdf", "scan_pdf")


def _mod(name):
    return importlib.import_module(f".{name}", __name__)


def types():
    return [t for n in MODULES for t in _mod(n).TYPES]


def module(kind):
    return next(_mod(n) for n in MODULES if kind in _mod(n).TYPES)


def kind(path, want="auto"):
    """The source type: the profile's source_type, or the first adapter whose detect says yes."""
    want = str(want or "auto").strip().lower()
    if want != "auto":
        if want not in types():
            sys.exit(f"ERROR: source_type '{want}' is not one of: auto {' '.join(types())}")
        return want
    for n in MODULES:
        m = _mod(n)
        if m.detect(path):
            return m.kind(path) if hasattr(m, "kind") else m.TYPES[0]
    sys.exit(f"ERROR: cannot tell what {path} is; set source_type in profile.yaml (one of: {' '.join(types())})")


def source(arg=""):
    """PATH from the command line, else the profile's source, else input/book.pdf. A relative path
    is read inside the selected work (as given, or from the engine folder as ./mb prints paths);
    from the current folder only when no work is selected."""
    raw = str(arg or C.cfg().get("source") or "").strip()
    if not raw:
        p = C.INPUT / "book.pdf"
        if not p.exists():
            sys.exit(f"ERROR: {p} not found. Set source in {C.rel(C.WS / 'profile.yaml')}, "
                     "or run ./mb init PATH, or put the scan at input/book.pdf")
        return p
    p = pathlib.Path(raw).expanduser()
    if not p.is_absolute() and (C.WS / "profile.yaml").exists():
        here = pathlib.Path.cwd() / p
        p = here if here.exists() and here.resolve().is_relative_to(C.WS.resolve()) else C.WS / p
    elif not p.is_absolute():
        p = pathlib.Path.cwd() / p
    if not p.exists():
        sys.exit(f"ERROR: {raw} not found ({p})")
    return p


def fingerprint(path):
    """Hash of a file, or of every file under a folder with its relative path."""
    path = pathlib.Path(path)
    if path.is_file():
        return C.sha(path)
    import hashlib
    h = hashlib.sha256()
    for f in sorted(x for x in path.rglob("*") if x.is_file()):
        h.update(f"{f.relative_to(path).as_posix()}\t{C.sha(f)}\n".encode())
    return h.hexdigest()[:16]


def unchanged(path, kind, force):
    """True when the same source was already read into pages that all still exist."""
    done = C.jload(C.WORK / "ingest.json", {})
    same = done.get("sha") == fingerprint(path) and done.get("type") == kind
    return not force and same and C.pages() and all((C.TRX / f"{p}.md").exists() for p in C.pages())


def remember(path, kind):
    C.jsave(C.WORK / "ingest.json", {"source": C.rel(path), "type": kind, "sha": fingerprint(path)})


def page_text(p, blocks, printed="-", starts_mid=False, ends_mid=False):
    yn = lambda v: "yes" if v else "no"
    return (f"<!-- page {p} | printed {printed} | starts_mid {yn(starts_mid)} | ends_mid {yn(ends_mid)} -->\n"
            + "\n\n".join(blocks) + "\n")


def paginate(chunks, maxw):
    """Blocks of a born-digital text -> pages: a new page at every top-level heading, at a lower
    heading once a page is well filled, and before any block that would overflow maxw words.
    A heading or front matter never ends a page."""
    from ..pagecheck import btype
    def level(c):
        t = btype(c)
        return int(t[1]) if t in ("h1", "h2", "h3", "h4") else 0
    top = min((level(c) for c in chunks if level(c)), default=0)
    pages, cur, w = [], [], 0
    for c in chunks:
        lv, n = level(c), len(c.split())
        held = cur and (level(cur[-1]) or btype(cur[-1]) == "front")
        if cur and not held and ((lv and (lv == top or w >= 0.6 * maxw)) or w + n > maxw):
            pages.append(cur)
            cur, w = [], 0
        cur.append(c)
        w += n
    return pages + [cur] if cur else pages


def drop_stale(keep):
    """Remove page files and markers of earlier ingests that are not in keep."""
    keep = set(keep)
    for f in list(C.TRX.glob("p*.*")):
        if re.fullmatch(r"p\d{4,}", f.stem) and f.stem not in keep and f.suffix in (".md", ".ok"):
            f.unlink()


def same_pages(want, force, spec=""):
    """Stops when the PDF pages asked for (1-based) are not the ones state/pages.json holds and force is not given:
    the page ids would come to name other pages than the transcriptions written under them."""
    have = sorted({p["src"] for p in C.jload(C.STATE / "pages.json", []) if p.get("src")})
    want = sorted(set(want))
    if have and have != want and not force:
        span = lambda a: f"{len(a)} pages, {a[0]}-{a[-1]}"
        sys.exit(f"ERROR: state/pages.json holds PDF pages ({span(have)}); this init asks for others ({span(want)}). "
                 f"Run ./mb init --force{' --pages=' + spec if spec else ''} to read them: each page id that comes to "
                 f"name another page loses its marker, and its file goes to {C.rel(C.TRX)}/stale/")


def renumber(new):
    """Page ids of the new page list whose PDF page or part differs from state/pages.json: each loses its marker and
    its page file goes to stale/ beside the page files. Call it before the new list is saved. -> those ids."""
    from ..merge import set_aside
    was = {p["id"]: (p.get("src"), p.get("part") or 0) for p in C.jload(C.STATE / "pages.json", [])}
    now = {p["id"]: (p.get("src"), p.get("part") or 0) for p in new}
    ids = sorted((i for i in set(was) | set(now) if was.get(i) != now.get(i)), key=lambda i: (len(i), i))
    for i in ids:
        (C.TRX / f"{i}.ok").unlink(missing_ok=True)
    box = set_aside(C.TRX, [(C.TRX / f"{i}.md", f"{i}.md") for i in ids])
    if box:
        print(f"  {len(list(box.iterdir()))} page files whose page changed went to {C.rel(box)}", flush=True)
    return ids


def accept(ids):
    """Run check-page on pages an adapter wrote and mark the clean ones done. -> {page: errors}."""
    from .. import pagecheck
    bad = {}
    for p in ids:
        E, _, _, m, _ = pagecheck.check_page(p)
        if E:
            bad[p] = E
        else:
            C.mark_ok(C.TRX / f"{p}.md", by="adapter", **m)
    for p, E in bad.items():
        for e in E[:3]:
            print("ERROR", e)
    return bad
