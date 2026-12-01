"""Card notation: shorthand such as AS, 10H, KD becomes the target's rank letter and a suit
symbol (Т♠ in Ukrainian), and every suit symbol of the source stays. The source shorthand
is the English one; the rank letters follow the target language, unchanged where unknown."""
import re
from mbk import common as C
from mbk.checks import check, mask

CARD = re.compile(r"(?<![A-Za-z0-9])(10|[2-9]|[AKQJ])([SHDC])(?![A-Za-z0-9])")
SUIT = {"S": "♠", "H": "♥", "D": "♦", "C": "♣"}
RANKS = {
    "uk": {"A": "Т", "K": "К", "Q": "Д", "J": "В"},
    "ru": {"A": "Т", "K": "К", "Q": "Д", "J": "В"},
    "de": {"A": "A", "K": "K", "Q": "D", "J": "B"},
    "fr": {"A": "A", "K": "R", "Q": "D", "J": "V"},
    "nl": {"A": "A", "K": "H", "Q": "V", "J": "B"},
    "pl": {"A": "A", "K": "K", "Q": "D", "J": "W"},
}


def _cards(s):
    """Card shorthand in a source segment; a single match is too likely to be an ordinary word."""
    cards = CARD.findall(s)
    return cards if len(cards) >= 2 else []


@mask("domain:card-magic")
def card_shorthand(s):
    return CARD.sub(" ", s) if _cards(s) else s


@check("CARD", needs="domain:card-magic")
def card(x):
    rank = RANKS.get(C.TGT_LANG, {})
    for r, s in _cards(x.s):
        want = rank.get(r, r) + SUIT[s]
        if want not in x.t:
            yield f"{r}{s} should appear as {want}"


@check("SUIT", needs="domain:card-magic")
def suit(x):
    for sym in SUIT.values():
        if x.s.count(sym) > x.t.count(sym):
            yield f"{sym} occurs {x.s.count(sym)}x in source, {x.t.count(sym)}x in target"
