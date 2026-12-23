import gzip
import importlib.util
import os
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pytest

from app.pipeline.lexicon import Lexicon

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_lexicon.py"
spec = importlib.util.spec_from_file_location("build_lexicon", SCRIPT)
build_lexicon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_lexicon)

# offset, file, type, number of lemmas (hexadecimal), lemma and id, number of pointers, pointers | definition; "examples"
NOUNS = """\
  1 The licence comes first.
00000001 03 n 01 entity 0 001 ~ 00000002 n 0000 | that which exists
00000002 05 n 02 animal 0 animate_being 0 002 @ 00000001 n 0000 ~ 00000003 n 0000 | a living  organism; "an animal"
00000003 05 n 01 dog 0 002 @ 00000002 n 0000 + 00000009 v 0101 | a member of the genus Canis; "it barked"; "the dog"
00000004 18 n 01 dog 1 001 @ 00000001 n 0000 | a dull person
00000005 05 n 01 Rex 0 001 @i 00000003 n 0000 | a known dog
"""
SENSES = """\
animal%1:05:00:: 00000002 1 60
animate_being%1:05:00:: 00000002 1 0
dog%1:05:00:: 00000003 1 42
dog%1:18:01:: 00000004 2 0
dog%2:38:00:: 00000009 1 2
rex%1:05:00:: 00000005 1 0
"""


@pytest.fixture
def synsets():
    return build_lexicon.read_synsets(NOUNS.splitlines())


@pytest.fixture
def senses():
    return build_lexicon.read_senses(SENSES.splitlines())


def test_wordnet_files(synsets, senses):
    assert synsets["00000002"] == {
        "file": 5, "lemmas": ["animal", "animate being"], "hypernyms": ["00000001"], "single": False,
        "gloss": 'a living organism; "an animal"',
    }  # fmt: skip
    assert (synsets["00000005"]["hypernyms"], synsets["00000005"]["single"]) == (["00000003"], True)
    assert senses["dog%1:18:01::"] == ("00000004", 2, 0)
    assert "dog%2:38:00::" not in senses  # a verb
    assert build_lexicon.english_index(senses)["dog"] == ["00000003", "00000004"]
    assert build_lexicon.count_below(synsets) == {
        "00000001": 4, "00000002": 2, "00000003": 1, "00000004": 0, "00000005": 0,
    }  # fmt: skip


def test_old_offsets_are_found_by_their_senses(senses):
    old = {"dog%1:05:00::": ("9", 1, 42), "animal%1:05:00::": ("8", 1, 60), "gone%1:05:00::": ("7", 1, 0)}

    assert build_lexicon.same_synsets(old, senses) == {"9": "00000003", "8": "00000002"}


def test_table_of_the_multilingual_wordnet():
    lines = ["# name\trus\turl\tlicence", "9-n\trus:lemma\tсобака", "9-v\trus:lemma\tследить", "7-n\trus:lemma\tничто"]

    assert build_lexicon.read_table(lines, {"9": "00000003"}) == {"собака": {"00000003": build_lexicon.TABLE_VOTES}}


@pytest.mark.parametrize(
    ("gloss", "expected"),
    [
        ("a car, an automobile (slang)", ["car", "automobile"]),
        ("dog; “the best friend” hound / cur", ["dog", "hound", "cur"]),
        ("хим., мед. золото", ["золото"]),
        ("бык или вол", ["бык", "вол"]),
        ("a surname, Ivanov", []),
        ("an animal that has four legs and barks", []),
    ],
)
def test_translations_in_a_dictionary_entry(gloss, expected):
    assert build_lexicon.translations(gloss) == expected


def test_dictionary_entries_vote_for_senses(senses):
    entries = [
        '{"word": "собака", "pos": "noun", "senses": [{"glosses": ["animal", "dog"]}, {"glosses": ["dogs"], "tags": ["form-of"]}]}',
        '{"word": "зверь", "pos": "noun", "senses": [{"glosses": ["animal"]}, {}]}',
        '{"word": "sobaka", "pos": "noun", "senses": [{"glosses": ["dog"]}]}',
        '{"word": "лаять", "pos": "verb", "senses": [{"glosses": ["dog"]}]}',
        '{"word": "лай", "pos": "verb", "related": [{"pos": "noun"}], "note": "\\"pos\\": \\"noun\\""}',
    ]
    russian = defaultdict(Counter)
    by_english = build_lexicon.english_senses(build_lexicon.english_index(senses))

    build_lexicon.add_dictionary(russian, entries, by_english, str, lambda texts: np.zeros((len(texts), 1)))

    assert russian == {"собака": {"00000003": 1.0, "00000004": 0.5}, "зверь": {"00000002": 1.0}}
    assert by_english("Dogs") == {"00000003": 1.0, "00000004": 0.5}
    assert build_lexicon.russian_senses(russian)("Собака") == {"00000003": pytest.approx(2 / 3), "00000004": pytest.approx(1 / 3)}
    assert build_lexicon.russian_senses(russian)("кот") == {}


def test_wording_of_an_entry_decides_between_the_senses(senses):
    entries = ['{"word": "зануда", "pos": "noun", "senses": [{"raw_glosses": ["(of people) dog"], "glosses": ["dog"]}]}']
    by_english = build_lexicon.english_senses(build_lexicon.english_index(senses))
    definitions = {"00000003": "an animal", "00000004": "one of the dull people"}
    votes = defaultdict(Counter)

    build_lexicon.add_dictionary(
        votes, entries, by_english, definitions.get, lambda texts: np.array([["people" in text] for text in texts], dtype=float)
    )

    assert votes["зануда"]["00000004"] > 5 * votes["зануда"]["00000003"]  # the first sense of "dog" is the animal
    assert votes["зануда"].total() == pytest.approx(1.5)


def test_correction_may_leave_what_is_below_where_it_was(synsets):
    build_lexicon.correct(synsets, ["5|dog: a member|3|entity|alone"])

    assert (synsets["00000003"]["file"], synsets["00000005"]["file"]) == (3, 5)


def test_corrections_move_a_sense_to_another_class(synsets, capsys):
    build_lexicon.correct(synsets, ["# comment", "18|dog: a dull|5|animal", "5|dog: a member|3|entity", "5|cat|5|animal"])

    assert (synsets["00000004"]["file"], synsets["00000004"]["hypernyms"]) == (5, ["00000002"])
    assert (synsets["00000003"]["file"], synsets["00000003"]["hypernyms"]) == (3, ["00000001"])
    assert (synsets["00000005"]["file"], synsets["00000005"]["hypernyms"]) == (3, ["00000003"])  # what is below comes along
    assert "5|cat|5|animal" in capsys.readouterr().out


@pytest.mark.parametrize("step", [1, -1])
def test_order_of_the_corrections_does_not_matter(synsets, step):
    lines = ["5|rex|7|entity", "5|dog: a member|18|dog: a dull", "18|dog: a dull|26|entity"]

    build_lexicon.correct(synsets, lines[::step])

    assert [synset["file"] for synset in synsets.values()] == [3, 5, 26, 26, 7]


def test_weak_guesses_are_dropped():
    votes = {"пёс": Counter({"a": 1.0, "b": 0.1}), "собака": Counter({"a": 3.0}), "a|b": Counter({"a": 9.0})}

    assert build_lexicon.names_of_synsets(votes) == {"a": [("собака", 3.0), ("пёс", 1.0)]}
    assert build_lexicon.names_of_synsets(votes, {"пёс": {}})["b"] == [("пёс", 0.1)]  # somebody has looked at it


def test_checked_names_go_first(synsets, capsys):
    russian, kazakh = {"00000002": [("зверь", 4.0), ("животное", 3.0)]}, {}
    lines = ["# comment", "5|animal|животное, тварь|жануар", "18|dog: a dull|зануда|", "5|unicorn|единорог|"]

    build_lexicon.put_checked_names(lines, build_lexicon.finder(synsets), [russian, kazakh])

    assert russian["00000002"] == [("животное", 6.0), ("тварь", 6.0), ("зверь", 4.0)]
    assert russian["00000004"] == [("зануда", 3.0)]
    assert kazakh["00000002"] == [("жануар", 3.0)]
    assert "unicorn" in capsys.readouterr().out


def test_reviewed_words_have_only_the_reviewed_senses(senses, capsys):
    votes = defaultdict(Counter, {"пёс": Counter({"a": 1.0}), "собака": Counter({"00000004": 8.0, "00000002": 6.0})})
    votes["Собака"]["00000003"] = 2.0  # a proper name keeps its capital letter
    lines = ["# comment", "ru|собака|dog%1:05:00::=7 dog%1:18:01::=2 animal%1:05:00::=1", "ru|волк|dog%1:05:00::=10", "ru|уже|"]

    usual = build_lexicon.read_usual_senses([*lines, "kk|ит|dog%1:05:00::=9 wolf%1:05:00::=1"], senses)
    build_lexicon.put_usual_senses(votes, usual["ru"])

    assert usual["kk"] == {"ит": {"00000003": 90}}
    assert "wolf%1:05:00::" in capsys.readouterr().out
    assert votes == {
        "пёс": {"a": 1.0}, "Собака": {"00000003": pytest.approx(5.6)}, "волк": {"00000003": build_lexicon.TABLE_VOTES},
        "собака": {"00000004": pytest.approx(1.6), "00000002": pytest.approx(0.8)},
    }  # fmt: skip


def test_word_that_is_no_noun_is_dropped(senses):
    votes = defaultdict(Counter, {"уже": Counter({"00000003": 1.0})})

    build_lexicon.put_usual_senses(votes, build_lexicon.read_usual_senses(["ru|уже|"], senses)["ru"])

    assert votes == {}


def test_reviewed_english_word_has_the_shares_of_the_review(synsets, senses):
    usual = {"en": {"dog": {"00000004": 100}}, "ru": {}, "kk": {}}

    lexicon = Lexicon(build_lexicon.rows(synsets, senses, {"dog%1:05:00::": ("9", 1, 42)}, [{}, {}], usual))

    (person, share), = lexicon.senses(["dog"], "en").items()
    assert (lexicon.gloss[person], share) == ("a dull person", 100)


def test_worker_reads_what_the_script_writes(synsets, senses):
    names = [{"00000003": [("собака", 3.0), ("пёс", 1.0)], "00000004": [("пёс", 0.1)]}, {"00000003": [("ит", 3.0)]}]
    old = {"dog%1:05:00::": ("9", 1, 42)}
    usual = {"en": {}, "ru": {"пёс": {"00000003": 90}}, "kk": {}}

    lexicon = Lexicon(build_lexicon.rows(synsets, senses, old, names, usual))

    dog, person = lexicon.senses(["dogs"], "en")
    assert (lexicon.gloss[dog], lexicon.gloss[person]) == ("a member of the genus Canis", "a dull person")
    assert lexicon.senses(["dog"], "en") == {dog: 42.5**0.5, person: 0.5}
    assert lexicon.describe(dog, "en") == 'dog (animal): a member of the genus Canis; "it barked"; "the dog"'
    assert lexicon.names["ru"][dog] == ["собака", "пёс"]
    assert lexicon.names["kk"][dog] == ["ит", "собака"]  # Kazakh texts may use the Russian word
    assert lexicon.senses(["собака"], "ru") == {dog: 3 * 42.5**0.5}
    assert lexicon.senses(["пёс"], "ru") == {dog: 90}  # reviewed, and it is no usual word for a person
    assert lexicon.names["ru"][person] == ["пёс"]
    assert [lexicon.name(s) for s in lexicon.parents[dog]] == ["animal"]
    assert lexicon.below[lexicon.parents[dog][0]] == 2
    assert [lexicon.name(s) for s in lexicon.single] == ["Rex"]


def test_place_with_a_proper_name_is_a_single_thing():
    places = """\
00000001 15 n 01 country 0 002 ~ 00000002 n 0000 ~ 00000003 n 0000 | a territory
00000002 15 n 02 Montenegro 0 Crna_Gora 0 001 @ 00000001 n 0000 | a country in Southeastern Europe
00000003 15 n 01 Balkan_country 0 001 @ 00000001 n 0000 | a country on the Balkan Peninsula
00000004 18 n 01 Greek 0 000 | a person from Greece
"""
    usual = {"en": {}, "ru": {}, "kk": {}}

    lexicon = Lexicon(build_lexicon.rows(build_lexicon.read_synsets(places.splitlines()), {}, {}, [{}, {}], usual))

    assert [lexicon.name(sense) for sense in lexicon.single] == ["Montenegro"]


def test_whole_build(tmp_path, monkeypatch):
    entry = '{{"word": "{}", "pos": "noun", "senses": [{{"glosses": ["{}"]}}]}}\n'
    tables = {"CLASS_NAMES": "5|animal|животное|жануар\n", "CORRECTIONS": "", "USUAL_SENSES": "ru|пёс|dog%1:05:00::=10\n"}
    sources = {
        "omw_rus.tab": "00000003-n\trus:lemma\tсобака\n",
        "omw_kaz.tab": "",
        "kk_en.jsonl": entry.format("ит", "dog"),
        "kk_ru.jsonl": entry.format("төбет", "собака"),
        **tables,
    }
    for name, text in sources.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    with gzip.open(tmp_path / "ru_en.jsonl.gz", "wt", encoding="utf-8") as f:
        f.write(entry.format("зверь", "animal"))
    for name in ("oewn.zip", "wordnet30.zip"):
        with zipfile.ZipFile(tmp_path / name, "w") as z:
            z.writestr("wordnet/data.noun", NOUNS)
            z.writestr("wordnet/index.sense", SENSES)
    for table in tables:
        monkeypatch.setattr(build_lexicon, table, tmp_path / table)
    monkeypatch.setattr(build_lexicon, "OUT", tmp_path / "out" / "lexicon.tsv.gz")
    monkeypatch.setattr("app.pipeline.embedding_client.encode_texts", lambda texts: np.zeros((len(texts), 1)))
    monkeypatch.setattr(sys, "path", sys.path[:])
    monkeypatch.setenv("EMBEDDING_MODEL_NAME", "the one of a local .env")

    build_lexicon.main(tmp_path)

    assert os.environ["EMBEDDING_MODEL_NAME"] == build_lexicon.ENCODER
    with gzip.open(build_lexicon.OUT, "rt", encoding="utf-8") as rows:
        lexicon = Lexicon(rows)
    dog, _ = lexicon.senses(["dog"], "en")
    assert [set(lexicon.senses([word], lang)) for word, lang in [("собака", "ru"), ("пёс", "ru")]] == [{dog}, {dog}]
    assert [max(found, key=found.get) for found in (lexicon.senses([word], "kk") for word in ("ит", "төбет"))] == [dog, dog]
    animal, = lexicon.parents[dog]
    assert (lexicon.names["ru"][animal][:2], lexicon.names["kk"][animal][0]) == (["животное", "зверь"], "жануар")


@pytest.mark.parametrize("table", [build_lexicon.CLASS_NAMES, build_lexicon.CORRECTIONS])
def test_tables_have_all_columns(table):
    lines = [line.removesuffix("|alone") for line in table.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]

    assert {len(line.split("|")) for line in lines} == {4}
    assert all(all(line.split("|")) for line in lines)
    assert len({tuple(line.split("|")[:2]) for line in lines}) == len(lines)


def test_table_of_usual_senses():
    lines = [line for line in build_lexicon.USUAL_SENSES.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    rows = [line.split("|") for line in lines]

    assert {lang for lang, _, _ in rows} == {"en", "ru", "kk"}
    assert len({(lang, word) for lang, word, _ in rows}) == len(rows)
    for lang, word, found in rows:
        shares = [int(item.split("=")[1]) for item in found.split()]
        assert word == word.lower() and (not shares or 9 <= sum(shares) <= 11), (lang, word)
