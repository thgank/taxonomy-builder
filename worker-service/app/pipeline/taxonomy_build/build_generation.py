"""Turns the terms of a collection into the edges of its taxonomy."""
from __future__ import annotations

import numpy as np

from app.db import Concept
from app.job_helper import add_job_event, update_job_status
from app.pipeline.embedding_client import encode_texts
from app.pipeline.lexicon import LANGUAGES, Lexicon, Usage, load_lexicon
from app.pipeline.taxonomy_build.build_context import CONTEXT_CHARS, BuildContext
from app.pipeline.taxonomy_build.lexical_tree import Term, Tree, grow_tree
from app.pipeline.taxonomy_build.text_relations import head_terms, pattern_pairs, shorter_names
from app.pipeline.taxonomy_quality import drop_redundant_edges, limit_depth, merge_duplicates, remove_cycles
from app.pipeline.word_senses import Senses, choose_senses, related_terms

MAX_CONTEXTS = 8  # of a term; the result is the same with 4 or 16
PEOPLE_AND_PLACES = (18, 15)  # their numbers in CATEGORY_ROOTS


def build_pairs(ctx: BuildContext) -> list[dict]:
    pairs = pattern_pairs(ctx.lang_groups, ctx.concepts)
    langs = {lang: len(chunks) for lang, chunks in ctx.lang_groups.items()}
    add_job_event(ctx.session, ctx.job_id, "INFO", f"Hearst patterns found {len(pairs)} relations across langs={langs}")
    update_job_status(ctx.session, ctx.job_id, "RUNNING", progress=30)
    if ctx.settings.method == "hearst":
        return limit_depth(drop_redundant_edges(remove_cycles(merge_duplicates(pairs))), ctx.settings.max_depth)

    tree = _tree(ctx, pairs, load_lexicon())
    add_job_event(
        ctx.session,
        ctx.job_id,
        "INFO",
        f"Tree: {len(ctx.concepts) - len(tree.left_out)} of {len(ctx.concepts)} terms placed, "
        f"{len(tree.classes)} classes added"
        + (f"; no class found for: {', '.join(tree.left_out)}" if tree.left_out else ""),
    )
    return tree.pairs


def _tree(ctx: BuildContext, found_in_text: list[dict], lexicon: Lexicon) -> Tree:
    names = shorter_names(ctx.concepts)
    heads = head_terms(ctx.concepts, names)
    parents: dict[str, list[dict]] = {}
    for pair in sorted(found_in_text, key=lambda p: (-p["evidence"]["documents"], -p["score"], p["hypernym"])):
        parents.setdefault(pair["hyponym"], []).append(pair)

    own = {c.canonical: _senses_of(c, lexicon) for c in ctx.concepts}
    candidates = {
        c.canonical: own[c.canonical] or _senses_of_head(c.canonical, names[c.canonical], lexicon, _lang(c)) for c in ctx.concepts
    }
    senses = _choose(ctx, {label: found for label, found in candidates.items() if found}, lexicon)
    terms = [
        Term(
            label=c.canonical,
            spellings=tuple(c.surface_forms or ()),
            mentions=len(ctx.mentions[c.canonical]),
            senses=senses.get(c.canonical, {}),
            known=bool(own[c.canonical]),
            heads=heads[c.canonical],
            parents=parents.get(c.canonical, ()),
        )
        for c in ctx.concepts
    ]
    lang = ctx.dominant_lang
    usage = Usage((chunk.text for chunk in ctx.lang_groups.get(lang, ())), lang, lexicon)
    return grow_tree(terms, lexicon, usage, lang, ctx.settings.max_depth)


def _lang(concept: Concept) -> str:
    lang = (concept.lang or "")[:2].lower()
    return lang if lang in LANGUAGES else "en"


def _senses_of(concept: Concept, lexicon: Lexicon) -> dict[int, float]:
    label, lang = concept.canonical, _lang(concept)
    found = dict(lexicon.senses([label], lang))
    if lang == "en":  # "assets" has a sense that "asset" has not
        for form in concept.surface_forms or ():
            if form.lower()[:3] == label.lower()[:3] and form.count(" ") == label.count(" "):
                found = lexicon.exact(form, lang) | found
    if " " not in label and label != label.lower():  # "Alpaca" the model is not the animal
        named = {s: weight for s, weight in found.items() if lexicon.is_proper_name(s, label, lang)}
        return named or ({} if lang == "en" else found)
    if lang == "en":  # and "newton" the unit is not the scientist
        somebody = {s for s in found if lexicon.file[s] in PEOPLE_AND_PLACES and lexicon.is_proper_name(s, label, lang)}
        return {s: weight for s, weight in found.items() if s not in somebody} or found
    return found


def _senses_of_head(label: str, names: list[str], lexicon: Lexicon, lang: str) -> dict[int, float]:
    for name in names:
        if name.isupper() and not label.isupper():
            continue  # "pre-trained LM" is not about lumens
        if found := lexicon.senses([name], lang):
            return found
    return {}


def _choose(ctx: BuildContext, candidates: dict[str, dict[int, float]], lexicon: Lexicon) -> dict[str, Senses]:
    texts = {chunk.id: chunk.text for chunks in ctx.lang_groups.values() for chunk in chunks}
    contexts = {}
    for label in candidates:
        found = ctx.mentions[label]
        spread = [found[i * len(found) // MAX_CONTEXTS] for i in range(MAX_CONTEXTS)] if len(found) > MAX_CONTEXTS else found
        contexts[label] = [
            " ".join(texts[chunk][max(0, start - CONTEXT_CHARS) : end + CONTEXT_CHARS].split()) for chunk, start, end in spread
        ]
    neighbours = related_terms({label: {chunk for chunk, _, _ in found} for label, found in ctx.mentions.items()})
    langs = {c.canonical: _lang(c) for c in ctx.concepts}
    return choose_senses(candidates, contexts, neighbours, lexicon, langs, lambda found: _encode(ctx, found))


def _encode(ctx: BuildContext, texts: list[str]) -> np.ndarray:
    try:
        return encode_texts(texts)
    except Exception as error:  # the model is not there and cannot be downloaded, the memory is full, ...
        message = f"No text encoder ({error}): senses are chosen without the sentences, expect more wrong edges"
        add_job_event(ctx.session, ctx.job_id, "WARN", message)
        return np.zeros((len(texts), 1))
