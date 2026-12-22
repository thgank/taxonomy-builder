#!/usr/bin/env python3
"""Build the noun lexicon of the worker: worker-service/app/resources/lexicon.tsv.gz

Classes, definitions and the is-a hierarchy come from Open English WordNet. Russian and Kazakh names are
matched to its classes through Wiktionary: the tables of the Open Multilingual Wordnet (keyed by WordNet 3.0
offsets) and the English and Russian translations that dictionary entries give.

    worker-service/.venv/bin/python scripts/build_lexicon.py [folder for the downloads, data/lexicon_sources by default]

The downloads take about 250 MB, and the text encoder of the worker needs several minutes.
See worker-service/app/resources/README.md for the format and licences.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import sys
import urllib.request
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from functools import cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "worker-service" / "app" / "resources" / "lexicon.tsv.gz"
CLASS_NAMES = Path(__file__).with_name("lexicon_class_names.tsv")
CORRECTIONS = Path(__file__).with_name("lexicon_corrections.tsv")
USUAL_SENSES = Path(__file__).with_name("lexicon_usual_senses.tsv")
ENCODER = "intfloat/multilingual-e5-small"
KAIKKI = "https://kaikki.org/dictionary"
SOURCES = {
    "oewn.zip": "https://github.com/globalwordnet/english-wordnet/releases/download/2026-edition/english-wordnet-2026-plus.zip",
    "wordnet30.zip": "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/wordnet.zip",
    "omw_rus.tab": "https://raw.githubusercontent.com/omwn/omw-data/main/wns/wikt/wn-wikt-rus.tab",
    "omw_kaz.tab": "https://raw.githubusercontent.com/omwn/omw-data/main/wns/wikt/wn-wikt-kaz.tab",
    "ru_en.jsonl.gz": f"{KAIKKI}/Russian/kaikki.org-dictionary-Russian.jsonl.gz",
    "kk_en.jsonl": f"{KAIKKI}/Kazakh/kaikki.org-dictionary-Kazakh.jsonl",
    "kk_ru.jsonl": "https://kaikki.org/ruwiktionary/%D0%9A%D0%B0%D0%B7%D0%B0%D1%85%D1%81%D0%BA%D0%B8%D0%B9/"
    "kaikki.org-dictionary-%D0%9A%D0%B0%D0%B7%D0%B0%D1%85%D1%81%D0%BA%D0%B8%D0%B9.jsonl",
}
GENERAL = 3  # the lexicographer file of the classes above all categories
PLACE = 15  # and that of the places
TABLE_VOTES = 3.0  # a row of the multilingual tables was matched to its sense, a translation was not
MAX_SENSES = 12
LEAST_SHARE = 0.15  # of the votes that the best sense of a word has
MAX_TRANSLATION_WORDS = 4  # longer glosses are definitions
CLOSENESS = 1.25  # how much the wording of an entry decides, per standard deviation of the similarities
CHECKED = 1.5  # times the votes of the best name from the dictionaries
EXAMPLES = '; "'  # what they start with in a gloss of WordNet
_OTHER_FORM = {"alt-of", "form-of", "romanization", "abbreviation"}
_PERSON_NAME_RE = re.compile(r"surname|given name|patronymic|diminutive", re.IGNORECASE)
_CYRILLIC_RE = re.compile(r"[а-яёәғқңөұүһі]", re.IGNORECASE)
_LABEL_RE = re.compile(r"^(?:[а-яё-]+\.,?\s+)+")  # "хим., мед. золото"

Votes = dict[str, Counter]  # word in lower case -> synset -> votes


def download(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        if not (folder / name).exists():
            print("downloading", url)
            part = folder / f"{name}.part"
            urllib.request.urlretrieve(url, part)
            part.rename(folder / name)


def member(archive: Path, name: str) -> Iterator[str]:
    with zipfile.ZipFile(archive) as z:
        path = next(n for n in z.namelist() if n.endswith(f"/{name}"))
        yield from io.TextIOWrapper(z.open(path), encoding="utf-8")


# -- WordNet --------------------------------------------------------------------------------------


def read_synsets(lines: Iterable[str]) -> dict[str, dict]:
    """data.noun: offset -> lexicographer file, lemmas, hypernyms, is it a single thing (Asia), definition with examples."""
    synsets = {}
    for line in lines:
        if not line[:8].isdigit():
            continue
        left, _, gloss = line.partition("|")
        field = left.split()
        count = int(field[3], 16)
        rest = field[4 + 2 * count :]
        pointers = [rest[1 + 4 * i : 5 + 4 * i] for i in range(int(rest[0]))]
        synsets[field[0]] = {
            "file": int(field[1]),
            "lemmas": [field[4 + 2 * i].replace("_", " ") for i in range(count)],
            "hypernyms": [target for symbol, target, pos, _ in pointers if symbol in ("@", "@i") and pos == "n"],
            "single": any(symbol == "@i" for symbol, *_ in pointers),
            "gloss": " ".join(gloss.split()),
        }
    return synsets


def read_senses(lines: Iterable[str]) -> dict[str, tuple[str, int, int]]:
    """index.sense: sense key of a noun -> offset, number of the sense, uses in the tagged corpus."""
    senses = {}
    for line in lines:
        key, offset, number, uses = line.split()[:4]
        if key.split("%")[1][0] == "1":
            senses[key.lower()] = (offset, int(number), int(uses))
    return senses


def english_index(senses: dict[str, tuple[str, int, int]]) -> dict[str, list[str]]:
    """lemma -> its synsets, the most usual sense first."""
    found = defaultdict(list)
    for key, (offset, number, _) in senses.items():
        found[key.split("%")[0].replace("_", " ")].append((number, offset))
    return {lemma: [offset for _, offset in sorted(set(numbers))] for lemma, numbers in found.items()}


def same_synsets(old: dict[str, tuple], new: dict[str, tuple]) -> dict[str, str]:
    """Offset in WordNet 3.0 -> the synset that shares most sense keys with it."""
    shared: dict[str, Counter] = defaultdict(Counter)
    for key, (offset, *_) in old.items():
        if key in new:
            shared[offset][new[key][0]] += 1
    return {offset: found.most_common(1)[0][0] for offset, found in shared.items()}


def children_of(synsets: dict[str, dict]) -> dict[str, list[str]]:
    children = defaultdict(list)
    for offset, synset in synsets.items():
        for parent in synset["hypernyms"]:
            children[parent].append(offset)
    return children


def all_below(offset: str, children: dict[str, list[str]]) -> set[str]:
    """The classes and members below a synset."""
    seen: set[str] = set()
    stack = [offset]
    while stack:
        for child in children.get(stack.pop(), ()):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return seen


def count_below(synsets: dict[str, dict]) -> dict[str, int]:
    children = children_of(synsets)
    return {offset: len(all_below(offset, children)) for offset in synsets}


def finder(synsets: dict[str, dict]) -> Callable[[int, str], list[str]]:
    """Finds senses by "first name" or "first name: beginning of the definition", the most general one last."""
    below = count_below(synsets)
    named = defaultdict(list)
    for offset in sorted(synsets, key=below.get):
        named[synsets[offset]["file"], synsets[offset]["lemmas"][0].lower()].append(offset)

    def find(file: int, name: str) -> list[str]:
        name, _, definition = name.partition(": ")
        return [offset for offset in named[file, name] if synsets[offset]["gloss"].startswith(definition)]

    return find


def correct(synsets: dict[str, dict], lines: Iterable[str]) -> None:
    """Hang the senses of lexicon_corrections.tsv under other classes. All rows speak of WordNet as it was.

    A sense gets the category of its new class. What is below it in the same file comes along, except for "alone".
    """
    find, old_file = finder(synsets), {offset: synset["file"] for offset, synset in synsets.items()}
    moved: dict[str, int] = {}
    left_behind = set()
    for line in lines:
        if line.startswith("#"):
            continue
        file, sense, new_file, new_class, *alone = line.rstrip("\n").split("|")
        found, above = find(int(file), sense), find(int(new_file), new_class) + find(GENERAL, new_class)
        if len(found) != 1 or not above:
            print("not in WordNet, or not clear:", line.strip())
            continue
        synsets[found[0]]["hypernyms"] = [above[-1]]
        moved[found[0]] = int(new_file)
        if alone:
            left_behind.add(found[0])

    @cache
    def file_of(offset: str) -> int:
        above = synsets[offset]["hypernyms"]
        if offset in moved and old_file[above[0]] == GENERAL:
            return moved[offset]
        if offset not in moved:
            above = [parent for parent in above if old_file[parent] == old_file[offset] and parent not in left_behind]
        return file_of(above[0]) if above else old_file[offset]

    for offset, synset in synsets.items():
        synset["file"] = file_of(offset)


# -- Names in other languages ---------------------------------------------------------------------


def read_table(lines: Iterable[str], current: dict[str, str]) -> Votes:
    votes: Votes = defaultdict(Counter)
    for line in lines:
        row = line.rstrip("\n").split("\t")
        if len(row) == 3 and row[0].endswith("-n") and row[0][:-2] in current:
            votes[row[2].replace("_", " ")][current[row[0][:-2]]] = TABLE_VOTES
    return votes


def translations(gloss: str) -> list[str]:
    """"a car, an automobile (slang)" -> ["car", "automobile"]."""
    if _PERSON_NAME_RE.search(gloss):
        return []
    gloss = _LABEL_RE.sub("", re.sub(r"\([^)]*\)|“[^”]*”", "", gloss).strip())
    found = []
    for part in re.split(r"[,;/]| or | или ", gloss):
        word = re.sub(r"^(?:an?|the)\s+", "", part.strip(" .:"), flags=re.IGNORECASE).strip()
        if word and len(word.split()) <= MAX_TRANSLATION_WORDS:
            found.append(word)
    return found


def add_dictionary(votes: Votes, lines: Iterable[str], senses_of, describe, encode) -> None:
    """Every translation in an entry votes for its senses; synonyms given together agree on one of them.

    The wording of the entry says which sense is meant, "(biology) cell": senses with a definition close to it
    get most of the votes.
    """
    found = []
    for line in lines:
        if '"pos": "noun"' not in line and '"pos": "name"' not in line:
            continue
        entry = json.loads(line)
        if entry.get("pos") not in ("noun", "name") or not _CYRILLIC_RE.search(entry["word"]):
            continue
        for sense in entry.get("senses", []):
            if sense.get("glosses") and not _OTHER_FORM & set(sense.get("tags", ())):
                possible: Counter = Counter()
                for word in translations(sense["glosses"][-1]):
                    possible.update(senses_of(word))
                if possible:
                    found.append((entry["word"], (sense.get("raw_glosses") or sense["glosses"])[-1], possible))

    texts = list(dict.fromkeys(text for _, wording, possible in found for text in (wording, *map(describe, possible))))
    vector = dict(zip(texts, encode(texts)))
    close = [np.array([vector[describe(o)] @ vector[wording] for o in possible]) for _, wording, possible in found]
    spread = np.concatenate([c - c.mean() for c in close if len(c) > 1] or [np.zeros(1)]).std() or 1.0
    for (word, _, possible), similar in zip(found, close):
        share = np.array(list(possible.values())) * np.exp(CLOSENESS * (similar - similar.max()) / spread)
        votes[word].update(dict(zip(possible, share / share.sum() * possible.total())))


def english_senses(index: dict[str, list[str]]):
    def senses_of(word: str) -> dict[str, float]:
        low = word.lower()
        found = index.get(low) or index.get(low.removesuffix("s")) or ()
        return {offset: 1 / (1 + i) for i, offset in enumerate(found)}

    return senses_of


def russian_senses(votes: Votes):
    by_word: Votes = defaultdict(Counter)
    for word, found in votes.items():
        by_word[word.lower()].update(found)

    def senses_of(word: str) -> dict[str, float]:
        found = by_word.get(word.lower(), {})
        total = sum(found.values())
        return {offset: count / total for offset, count in found.items()}

    return senses_of


def read_usual_senses(lines: Iterable[str], senses: dict[str, tuple[str, int, int]]) -> dict[str, dict[str, dict[str, int]]]:
    """lexicon_usual_senses.tsv: language -> word -> synset -> how usual this sense is, in percent."""
    usual: dict[str, dict[str, dict[str, int]]] = {"en": {}, "ru": {}, "kk": {}}
    for line in lines:
        if line.startswith("#"):
            continue
        lang, word, found = line.rstrip("\n").split("|")
        shares = usual[lang][word] = {}
        for key, tenths in (item.split("=") for item in found.split()):
            if key in senses:
                shares[senses[key][0]] = 10 * int(tenths)
            else:
                print("not in WordNet:", word, key)
    return usual


def put_usual_senses(votes: Votes, usual: dict[str, dict[str, int]]) -> None:
    """A reviewed word has the senses from the review and no other ones."""
    spelled = defaultdict(list)
    for word in sorted(votes):  # capital letters first
        spelled[word.lower()].append(word)
    for word, shares in usual.items():
        spelling = {offset: s for s in spelled[word] for offset in votes[s]}
        most = max((count for s in spelled[word] for count in votes[s].values()), default=TABLE_VOTES)
        for s in spelled[word]:
            del votes[s]
        for offset, share in shares.items():
            votes[spelling.get(offset, word)][offset] = most * share / 100


def names_of_synsets(votes: Votes, reviewed: Iterable[str] = ()) -> dict[str, list[tuple[str, float]]]:
    """Weak guesses are dropped: a word keeps the senses that have a fair share of its votes."""
    names = defaultdict(list)
    for word, found in votes.items():
        best = found.most_common(MAX_SENSES)
        least = 0 if word.lower() in reviewed else LEAST_SHARE * best[0][1]
        for offset, count in best:
            if count >= least and not set(word) & set("|~\t"):
                names[offset].append((word, round(count, 2)))
    return {offset: sorted(found, key=lambda n: (-n[1], len(n[0]), n[0])) for offset, found in names.items()}


def put_checked_names(lines: Iterable[str], find: Callable[[int, str], list[str]], names: list[dict]) -> None:
    """`names`: Russian and Kazakh, in the order of the columns. A name means the largest class that has it."""
    for line in lines:
        if line.startswith("#"):
            continue
        file, english, *columns = line.rstrip("\n").split("|")
        same = find(int(file), english)
        if not same:
            print("not in WordNet:", file, english)
            continue
        offset = same[-1]
        for found, column in zip(names, columns):
            others = found.get(offset, [])
            checked = column.split(", ")
            votes = CHECKED * max((count for _, count in others), default=2)
            found[offset] = [(name, votes) for name in checked] + [o for o in others if o[0] not in checked]


# -- Output ---------------------------------------------------------------------------------------


def rows(
    synsets: dict[str, dict], senses: dict[str, tuple], old: dict[str, tuple], names: list[dict], usual: dict[str, dict]
) -> Iterator[str]:
    """`names`: Russian and Kazakh, in the order of the columns. `usual`: the reviewed words of every language."""

    def share(lang: str, name: str, offset: str) -> str:
        shares = usual[lang].get(name.lower())
        return "" if shares is None else f"~{shares.get(offset, 0)}"

    number = {offset: i for i, offset in enumerate(synsets)}
    below = count_below(synsets)
    known = {}
    for key, (offset, sense_number, _) in senses.items():
        uses = old[key][2] if key in old else 0  # only WordNet 3.0 has the counts
        known[key.split("%")[0].replace("_", " "), offset] = (sense_number, uses)
    for offset, synset in synsets.items():
        lemmas = []
        for lemma in synset["lemmas"]:
            n, uses = known.get((lemma.lower(), offset), (1, 0))
            reviewed = share("en", lemma, offset)
            lemmas.append(f"{lemma}~{n}~{uses}{reviewed}" if uses or reviewed else f"{lemma}~{n}" if n > 1 else lemma)
        other = [
            "|".join(f"{name}~{count:g}{share(lang, name, offset)}" for name, count in found.get(offset, ()))
            for lang, found in zip(("ru", "kk"), names)
        ]
        parents = ",".join(str(number[p]) for p in synset["hypernyms"])
        named = synset["file"] == PLACE and all(w[0].isupper() for lemma in synset["lemmas"] for w in lemma.split())
        single = synset["single"] or (named and not below[offset])  # Montenegro and ancient Greece are not marked
        size = "" if single else str(below[offset])
        yield "\t".join([str(synset["file"]), parents, size, "|".join(lemmas), synset["gloss"], *other])


def main(folder: Path) -> None:
    sys.path.insert(0, str(ROOT / "worker-service"))
    os.environ["EMBEDDING_MODEL_NAME"] = ENCODER  # a local .env may name another one
    from app.pipeline.embedding_client import encode_texts

    download(folder)
    synsets = read_synsets(member(folder / "oewn.zip", "data.noun"))
    find = finder(synsets)  # the tables speak of WordNet as it was
    correct(synsets, CORRECTIONS.open(encoding="utf-8"))
    senses = read_senses(member(folder / "oewn.zip", "index.sense"))
    old = read_senses(member(folder / "wordnet30.zip", "index.sense"))
    current = same_synsets(old, senses)
    by_english = english_senses(english_index(senses))

    def describe(offset: str) -> str:
        synset = synsets[offset]
        above = ", ".join(synsets[h]["lemmas"][0] for h in synset["hypernyms"][:1])
        return f"{', '.join(synset['lemmas'][:4])} ({above}): {synset['gloss'].split(EXAMPLES)[0]}"

    usual = read_usual_senses(USUAL_SENSES.open(encoding="utf-8"), senses)
    russian = read_table((folder / "omw_rus.tab").open(encoding="utf-8"), current)
    add_dictionary(russian, gzip.open(folder / "ru_en.jsonl.gz", "rt", encoding="utf-8"), by_english, describe, encode_texts)
    put_usual_senses(russian, usual["ru"])
    russian_names = names_of_synsets(russian, usual["ru"])

    def describe_in_russian(offset: str) -> str:
        return ", ".join(name for name, _ in russian_names.get(offset, ())[:4]) + " / " + describe(offset)

    kazakh = read_table((folder / "omw_kaz.tab").open(encoding="utf-8"), current)
    add_dictionary(kazakh, (folder / "kk_en.jsonl").open(encoding="utf-8"), by_english, describe, encode_texts)
    kk_ru = (folder / "kk_ru.jsonl").open(encoding="utf-8")
    add_dictionary(kazakh, kk_ru, russian_senses(russian), describe_in_russian, encode_texts)

    put_usual_senses(kazakh, usual["kk"])

    names = [russian_names, names_of_synsets(kazakh, usual["kk"])]
    put_checked_names(CLASS_NAMES.open(encoding="utf-8"), find, names)

    OUT.parent.mkdir(exist_ok=True)
    text = "\n".join(rows(synsets, senses, old, names, usual)) + "\n"
    with gzip.GzipFile(OUT, "wb", mtime=0) as f:
        f.write(text.encode("utf-8"))
    print(f"{len(synsets)} classes, {len(russian)} Russian and {len(kazakh)} Kazakh words, {OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "lexicon_sources")
