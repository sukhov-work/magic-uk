"""Protected content, on for every work: fenced code, inline code, URLs and placeholders
({name}, {{ x }}, %s) come through unchanged, and a front-matter block keeps its keys with
only the values of title, description, summary and sidebar_label translated. Both gates
leave the later checks only the text that is meant to be translated."""
import collections, re
from . import check

FENCE = re.compile(r"^(`{3,}|~{3,})[^\n]*\n.*?^\1[ \t]*$", re.M | re.S)
CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)")
URL = re.compile(r"\b(?:https?|ftp)://[^\s<>()\[\]\"'«»]*[^\s<>()\[\]\"'«».,;:!?]")
PLACEHOLDER = re.compile(r"\{\{.*?\}\}|\{[A-Za-z_][\w.]*\}|\{\d+\}"
                         r"|%(?:\d+\$)?(?:\([A-Za-z_]\w*\))?[-+0#]*\d*(?:\.\d+)?[sdifxXeEgGc]")
FRONT = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*\Z", re.S)
KEY = re.compile(r"([A-Za-z_][\w-]*)[ \t]*:(.*)")
FREE = ("title", "description", "summary", "sidebar_label")


def split(text):
    """(protected pieces in order, the text with each piece blanked)."""
    found = []
    for rx in (FENCE, CODE, URL, PLACEHOLDER):
        found += [m.group(0) for m in rx.finditer(text)]
        text = rx.sub(" ", text)
    return found, text


def front(text):
    """Key -> value of a front-matter block, or None when the text is not one."""
    m = FRONT.match(text.strip())
    if not m:
        return None
    out, key = {}, None
    for line in m.group(1).splitlines():
        k = KEY.match(line)
        if k and not line[:1].isspace():
            key = k.group(1)
            out[key] = k.group(2).strip()
        elif key:
            out[key] += "\n" + line
    return out


def _free(fm):
    return "\n\n".join(fm[k].strip("\"' ") for k in FREE if fm.get(k))


@check("FRONT_MATTER", kind="gate")
def front_matter(x):
    fs = front(x.s)
    if fs is None:
        return
    ft = front(x.t)
    if ft is None:
        yield "the front-matter block was not kept"
        return
    if set(fs) != set(ft):
        yield f"front-matter keys differ: {sorted(set(fs) - set(ft))} missing, {sorted(set(ft) - set(fs))} extra"
    changed = [k for k in fs if k in ft and k not in FREE and fs[k] != ft[k]]
    if changed:
        yield f"only {', '.join(FREE)} may be translated in front matter; changed: {changed}"
    x.s, x.t = _free(fs), _free(ft)


@check("PROTECTED", kind="gate")
def protected(x):
    ps, x.s = split(x.s)
    pt, x.t = split(x.t)
    a, b = collections.Counter(ps), collections.Counter(pt)
    if a != b:
        cut = lambda c: [p if len(p) <= 40 else p[:37] + "..." for p in c.elements()][:4]
        yield f"code, URLs and placeholders must stay as they are; missing {cut(a - b)}, extra {cut(b - a)}"
