from __future__ import annotations

import re

GENERIC_TERMS = {
    "such", "type", "kind", "form", "sort", "other", "common", "include",
    "includes", "used", "provide", "provides", "process", "term", "service",
    "services", "product", "products", "такой", "такие", "тип", "вид", "форма",
    "түр", "нысан", "санат", "жалпы", "негізгі", "қызмет", "процесс",
}
GENERIC_PARENT_TERMS = {
    "thing", "entity", "object", "item", "category", "class", "group",
    "set", "kind", "type",
    "түр", "санат", "топ",
}
BAD_PARENT_SINGLE_TOKENS = {
    "also", "which", "usually", "many", "significant", "typically", "over",
    "major", "mostly", "often", "much", "several", "various",
    "около", "примерно", "также", "том", "числе",
    "кез", "кезінде", "үшін", "арқылы", "және", "мен",
}
BAD_GENERIC_SINGLE_TOKENS = BAD_PARENT_SINGLE_TOKENS | {
    "high", "low", "new", "old", "good", "bad", "large", "small", "different",
    "same", "general", "specific", "important", "common", "main", "basic",
    "certain", "other", "another", "more", "less", "most", "least", "than",
    "түр", "санат", "негізгі", "жалпы", "қызмет", "мысал",
}
BAD_GENERIC_PHRASES = {
    "том числе",
    "в том числе",
    "составляет около",
    "около",
    "кез келген",
    "соның ішінде",
    "атап айтқанда",
}
TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
TECH_NOISE_TOKENS = {
    "kw", "mw", "gw", "kwh", "mwh", "gwh", "twh",
    "ah", "mah", "cm", "cm2", "cm3", "mm", "kv", "hz",
    "mg", "kg", "doi", "isbn", "issn", "pmid",
    "bmatrix", "latex", "fig", "table",
}
NOISE_LABEL_PATTERNS = [
    re.compile(r"^(?:doi|isbn|issn|pmid)\b", re.IGNORECASE),
    re.compile(r"^[a-z]{1,2}\d+[a-z0-9]*$", re.IGNORECASE),
    re.compile(r"^\d+[a-z]{1,3}$", re.IGNORECASE),
    re.compile(r".*\b(?:bmatrix|latex|arxiv)\b.*", re.IGNORECASE),
]
def tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text)]


def normalize_candidate(text: str) -> str | None:
    text = re.sub(r"\s+", " ", text.strip().lower())
    text = re.sub(r"^[^\w]+|[^\w]+$", "", text, flags=re.UNICODE)
    if len(text) < 2:
        return None
    if text in BAD_GENERIC_PHRASES:
        return None
    tokens = tokenize(text)
    if not tokens:
        return None
    if len(tokens) == 1 and tokens[0] in GENERIC_TERMS:
        return None
    if len(tokens) > 1:
        tokens = [t for t in tokens if t not in GENERIC_TERMS]
    if not tokens:
        return None
    if len(tokens) == 1 and tokens[0] in GENERIC_TERMS:
        return None
    normalized = " ".join(tokens).strip()
    return normalized if len(normalized) >= 2 else None


def is_low_quality_label(label: str) -> bool:
    norm = normalize_candidate(label)
    if not norm:
        return True
    if norm in BAD_GENERIC_PHRASES:
        return True
    if any(phrase in norm for phrase in BAD_GENERIC_PHRASES if " " in phrase):
        return True
    if any(pat.match(norm) for pat in NOISE_LABEL_PATTERNS):
        return True
    toks = tokenize(norm)
    if not toks:
        return True
    if len(toks) > 4:
        return True
    if len(toks) >= 3 and len(set(toks)) < len(toks):
        return True
    if len(toks) == 1 and toks[0] in GENERIC_TERMS:
        return True
    if len(toks) == 1 and toks[0] in BAD_GENERIC_SINGLE_TOKENS:
        return True
    tech_count = sum(1 for t in toks if t in TECH_NOISE_TOKENS)
    if len(toks) == 1 and tech_count == 1:
        return True
    if tech_count == len(toks):
        return True
    if any(ch.isdigit() for ch in "".join(toks)):
        alpha_lens = [len("".join(ch for ch in t if ch.isalpha())) for t in toks]
        if len(toks) == 1 and alpha_lens[0] < 3:
            return True
    if len(toks) == 1 and len(toks[0]) <= 2:
        return True
    return False
