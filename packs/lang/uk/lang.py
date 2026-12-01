"""Ukrainian: words in Cyrillic only, word forms by pymorphy3, and the checks only Ukrainian
needs: Russian letters, active participles, possessive density, dash density."""
import functools, re
from mbk.checks import check

WORD = re.compile(r"[А-Яа-яЄєІіЇїҐґ]+(?:['’ʼ][А-Яа-яЄєІіЇїҐґ]+)*")
RUS = re.compile(r"[ыэъёЫЭЪЁ]")
PART = re.compile(r"\b[а-яіїєґ']+(?:уч|юч|ач|яч)(?:ий|а|е|і|ого|ої|ому|им|их|ими|у|ій)\b", re.I)
PART_OK = {"гарячий", "колючий", "летючий", "блискучий", "балакучий", "співучий", "плакучий", "пекучий", "жагучий",
           "родючий", "живучий", "терплячий", "ледачий", "добрячий", "неминучий", "могутній", "квапливий", "лежачий",
           "стоячий", "сидячий", "ходячий", "зрячий", "незрячий", "гулящий", "путящий", "болючий", "липучий", "тягучий",
           "текучий", "сипучий", "кипучий", "пахучий", "смердючий", "скрипучий", "тріскучий", "ревучий", "несучий"}
POSS = re.compile(r"\b(ваш\w*|сво[їйєюг]\w*|свій)\b", re.I)
_morph = None


@functools.lru_cache(maxsize=200000)
def forms(w):
    """All candidate lemmas of a word (every parse), plus the word itself. Every parse, not
    only the first, keeps the glossary check robust when the dictionary guesses wrong on
    loanwords (палмінгу, вольту)."""
    global _morph
    if _morph is None:
        import pymorphy3
        _morph = pymorphy3.MorphAnalyzer(lang="uk")
    w = w.lower().replace("’", "'").replace("ʼ", "'")
    return frozenset([w] + [p.normal_form for p in _morph.parse(w)])


def is_active_participle(w):
    """The dictionary form for adjectival forms in -учий/-ючий/-ачий/-ячий (not nouns such as «глядача»), else None."""
    forms(w)
    ps = _morph.parse(w.lower())
    if any(str(x.tag.POS) == "NOUN" for x in ps):
        return None
    for x in ps:
        if str(x.tag.POS) in ("ADJF", "PRTF") and re.search(r"(уч|юч|ач|яч)ий$", x.normal_form):
            return x.normal_form
    return None


@check("RUSSIAN_LETTER", needs="lang:uk")
def russian_letter(x):
    if RUS.search(x.t):
        yield "".join(sorted(set(RUS.findall(x.t))))


@check("PARTICIPLE", "WARN", needs="lang:uk")
def participle(x):
    for m in PART.finditer(x.t):
        nf = is_active_participle(m.group(0))
        if nf and nf not in PART_OK:
            yield f"«{m.group(0)}»: active participle; rephrase with «що …» or an adjective"


@check("POSSESSIVES", "WARN", needs="lang:uk")
def possessives(x):
    n, k = max(1, len(x.toks)), len(POSS.findall(x.t))
    if n >= 40 and k / n > 0.045:
        yield f"{k} «ваш/свій» in {n} words; the source's possessives were carried over"


@check("DASH_DENSITY", "WARN", needs="lang:uk")
def dash_density(x):
    n = max(1, len(x.toks))
    if n >= 40 and x.t.count("—") / n > 0.03:
        yield f"{x.t.count('—')} dashes in {n} words"
