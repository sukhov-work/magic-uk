"""Word matching for any language pair: glossary terms in the source text, word forms and
terms in the target text, and the script a text is written in.

Word forms fall back in three steps: the language pack's lang.py (`WORD`, `forms`), then a
general lemmatizer that knows the language, then the stem alone. English source terms keep
an inflection-tolerant pattern; other source languages are matched word by word the same
way target terms are."""
import functools, importlib.util, re
from . import common as C

WORD = re.compile(r"[^\W\d_]+(?:['’ʼ][^\W\d_]+)*")
SEP = r"[-‐\s]?"
SCRIPTS = {  # ISO 15924 code: (name, letter ranges)
    "Latn": ("LATIN", "A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F\u1E00-\u1EFF"),
    "Cyrl": ("CYRILLIC", "\u0400-\u052F"),
    "Grek": ("GREEK", "\u0370-\u03FF\u1F00-\u1FFF"),
    "Armn": ("ARMENIAN", "\u0531-\u0587"),
    "Hebr": ("HEBREW", "\u05D0-\u05EA"),
    "Arab": ("ARABIC", "\u0620-\u064A\u066E-\u06D3"),
    "Deva": ("DEVANAGARI", "\u0900-\u097F"),
    "Thai": ("THAI", "\u0E01-\u0E5B"),
    "Geor": ("GEORGIAN", "\u10A0-\u10FF"),
    "Hang": ("HANGUL", "\uAC00-\uD7A3"),
    "Hani": ("HAN", "\u4E00-\u9FFF"),
    "Jpan": ("JAPANESE", "\u3041-\u30FF\u4E00-\u9FFF"),
}
REFS = {  # source language: (page reference, figure reference with the number as group 1)
    "en": (r"\b(?:pages?|pp?\.)\s*\d+(?:\s*[-–]\s*\d+)?", r"\bFig(?:ure|s)?\.?\s*(\d+)"),
}


@functools.lru_cache(maxsize=None)
def module(path):
    """A pack's Python file as a module, loaded once; None when the file does not exist."""
    p = C.PACKS / path
    if not p.exists():
        return None
    spec = importlib.util.spec_from_file_location("mbpack_" + re.sub(r"\W", "_", path[:-3]), p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def pack(lang):
    """lang.py of the pack for a language: the profile's language pack for the target language,
    packs/lang/<code>/ for any other; None when there is none."""
    name = C.lang_pack().name if lang == C.TGT_LANG else lang
    return module(f"lang/{name}/lang.py")


def typography(lang):
    """typography.yaml of a language's own pack, or {}. C.typography() is the target's, merged."""
    import yaml
    f = C.PACKS / "lang" / lang / "typography.yaml"
    return (yaml.safe_load(f.read_text(encoding="utf-8")) or {}) if f.exists() else {}


@functools.lru_cache(maxsize=None)
def _lemmatizer(lang):
    try:
        import simplemma
        simplemma.lemmatize("a", lang)
    except (ImportError, ValueError):
        return None
    return simplemma.lemmatize


def _norm(w):
    return w.lower().replace("’", "'").replace("ʼ", "'")


def word_rx(lang):
    p = pack(lang)
    return getattr(p, "WORD", None) or WORD


def tokens(text, lang=None):
    """Lowercased words of a text in one language (the target by default)."""
    return [_norm(t) for t in word_rx(lang or C.TGT_LANG).findall(text)]


@functools.lru_cache(maxsize=200000)
def forms(w, lang=None):
    """Candidate dictionary forms of a lowercased word, the word itself included."""
    lang = lang or C.TGT_LANG
    p = pack(lang)
    if p is not None and hasattr(p, "forms"):
        return p.forms(w)
    base = lang.split("-")[0]
    lem = _lemmatizer(base)
    if lem is None:
        return frozenset([w])
    return frozenset([w] + [lem(x, base).lower() for x in (w, w.capitalize())])


def word_match(tok, term_word, lang=None):
    """Inflection-tolerant match of one text token against one term word."""
    if forms(tok, lang) & forms(term_word, lang):
        return True
    n = len(term_word)
    if n >= 5:  # stem match for words the dictionary does not know
        return tok.startswith(term_word[:n - 1]) and len(tok) - n <= 3
    return tok.startswith(term_word) and len(tok) - n <= 3 and n >= 3


def _hits(toks, tw, lang):
    """(start, length) in toks of each occurrence of the term words tw. The tokenizer already
    splits at hyphens; a term of several words also matches them joined into one token, and a
    one-word term also matches two tokens that split it, each holding a real part of it."""
    n, joined = len(tw), "".join(tw)
    for i in range(len(toks)):
        if i + n <= len(toks) and all(word_match(toks[i + j], tw[j], lang) for j in range(n)):
            yield i, n
        elif n > 1 and toks[i][:2] == joined[:2] and word_match(toks[i], joined, lang):
            yield i, 1
        elif n == 1 and i + 1 < len(toks) and _split(toks[i], toks[i + 1], joined, lang):
            yield i, 2


def _split(a, b, word, lang):
    """True when a starts the word and b is the rest of it, three letters or more, inflected or not."""
    rest = word[len(a):]
    return len(a) >= 2 and len(rest) >= 3 and word.startswith(a) and word_match(b, rest, lang)


def term_in(toks, term, lang=None):
    """True if the term, of one word or several, occurs in the token list in any spelling."""
    tw = tokens(term, lang)
    return bool(tw) and next(_hits(toks, tw, lang), None) is not None


def _spellings(v):
    """Regex of one term variant written hyphenated, spaced or joined (finger-palm, finger palm,
    fingerpalm). A one-word variant may be split once: two letters or more, then three or more."""
    parts = [p for p in re.split(r"[-‐\s]+", v.strip()) if p]
    if len(parts) > 1:
        return SEP.join(map(re.escape, parts))
    w = parts[0] if parts else v
    return "(?:" + "|".join([re.escape(w)] + [re.escape(w[:i]) + SEP + re.escape(w[i:]) for i in range(2, len(w) - 2)]) + ")"


def _en_pattern(variants, case=False):
    """Word-boundary regex for English term variants, tolerant of simple inflection; case: capitals as written."""
    alts = []
    for v in variants:
        e = _spellings(v)
        if v[-1:].isalpha():
            e += r"(?:s|es|d|ed|ing)?"
        alts.append(e)
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(alts) + r")(?![A-Za-z])", 0 if case else re.I)


def source_finder(variants, lang=None, case=False):
    """text -> [(start, end)] of every variant of one glossary term in source text. case: a variant written with
    capitals (a title) matches only where its words are capitalised as written; an all-lowercase one in any case."""
    lang = lang or C.SRC_LANG
    strict = [v for v in variants if case and v != v.lower()]
    if not strict:
        return _finder(variants, lang)
    finds = [_finder(strict, lang, True)] + ([_finder([v for v in variants if v not in strict], lang)]
                                             if len(strict) < len(variants) else [])
    return lambda text: [s for f in finds for s in f(text)]


def _finder(variants, lang, case=False):
    if lang.split("-")[0] == "en":
        rx = _en_pattern(variants, case)
        return lambda text: [m.span() for m in rx.finditer(text)]
    wrx = word_rx(lang)
    tws = [(tw, wrx.findall(v)) for v in variants for tw in [tokens(v, lang)] if tw]

    def same(ms, i, words):
        return not case or all(ms[i + j].group(0)[:1].isupper() == w[:1].isupper() for j, w in enumerate(words))

    def find(text):
        ms = list(wrx.finditer(text))
        toks = [_norm(m.group(0)) for m in ms]
        return [(ms[i].start(), ms[i + k - 1].end()) for tw, ow in tws for i, k in _hits(toks, tw, lang)
                if same(ms, i, ow[:k])]
    return find


@functools.lru_cache(maxsize=None)
def refs(lang):
    """(page reference, figure reference) patterns of a source language, None where unknown.
    A language without an entry takes the figure word from its own pack's typography."""
    page, fig = REFS.get(lang.split("-")[0], (None, None))
    stem = typography(lang).get("figure_ref") if fig is None else None
    if stem:
        fig = rf"\b{re.escape(stem)}\w*\.?\s*(\d+)"
    return tuple(re.compile(p, re.I) if p else None for p in (page, fig))


def script(text):
    """ISO 15924 code of the script most letters of the text are written in; '' without letters."""
    n = {k: len(re.findall(f"[{r}]", text)) for k, (_, r) in SCRIPTS.items()}
    best = max(n, key=n.get)
    return best if n[best] else ""


def script_words(text, code):
    """Words of three characters or more in one script."""
    r = SCRIPTS[code][1]
    return re.findall(f"[{r}][{r}'’-]{{2,}}", text)
