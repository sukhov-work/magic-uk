"""Style: the forbidden patterns of the language pack and the domain packs (blacklist tables)."""
from . import check


@check("STYLE", "WARN")
def blacklist(x):
    for rx, fix, typ, sev in x.u.bl:
        for m in rx.finditer(x.t):
            yield sev, "STYLE_" + typ.upper(), f"«{m.group(0)}» -> {fix}"
