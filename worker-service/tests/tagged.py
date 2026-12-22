"""Hand-tagged sentences: the tests must not depend on installed spaCy models."""
from __future__ import annotations

import re

from app.pipeline.noun_phrases import Token

_PIECE_RE = re.compile(r"(?P<text>[^/~]+?)(?:/(?P<tag>[NPAVX])(?P<flag>[pd]?))?(?::(?P<case>[A-Z][a-z]+))?(?:=(?P<lemma>\S+))?")
_POS = {"N": "NOUN", "P": "PROPN", "A": "ADJ", "V": "VERB", "X": "AUX", None: "DET"}


def tagged(sentence: str) -> list[Token]:
    """ "big/A cars/Np run/V" -> tokens.

    N noun, P proper name, A adjective, V verb, X auxiliary, no tag for all other words. After the tag "p" means
    plural and "d" a past participle; ":Gen" is a Russian case, "=car" the lemma. "~" glues tokens: "first/A~-~person/N".
    """
    tokens, start = [], 0
    for word in sentence.split():
        pieces = word.split("~")
        for i, piece in enumerate(pieces):
            m = _PIECE_RE.fullmatch(piece)
            text, plural = m["text"], m["flag"] == "p"
            lemma = m["lemma"] or text.lower()
            if plural and not m["lemma"] and text.isascii():
                lemma = lemma.removesuffix("s")
            number = ("Plur" if plural else "Sing") if m["tag"] in ("N", "P") else ""
            last = i == len(pieces) - 1
            tokens.append(Token(text, lemma, _POS[m["tag"]], number, m["case"] or "", m["flag"] == "d", last, start))
            start += len(text) + last
    return tokens
