"""A lexicon of a few dozen classes: the tests must not depend on the real one, nor on any model."""
from __future__ import annotations

import zlib

import numpy as np

from app.pipeline.lexicon import Lexicon

# WordNet file | names (~ uses in texts, # number of the sense, @ a single thing) | classes above | definition | Russian | Kazakh (~ votes)
CLASSES = """
3  | entity                        |                | everything that exists
3  | act                           | entity         | something that people do
3  | animal, creature              | entity         | a living being that can move         | животное | жануар
3  | artifact                      | entity         | a man-made thing                     | артефакт
3  | cognition                     | entity         | the result of thinking
3  | group                         | entity         | a number of things together
3  | location                      | entity         | a point in space                     | место
3  | natural object                | entity         | a thing that nature made
3  | person                        | entity         | a human being                        | человек | адам
3  | organism                      | entity         | a living thing
3  | plant                         | organism       | a living thing without locomotion    | растение
4  | activity                      | act            | any specific behavior                | деятельность | қызмет
4  | sport~20                      | activity       | an active game with rules            | спорт | спорт
4  | football~9                    | sport          | a game with a ball for two teams     | футбол
4  | tennis~5                      | sport          | a game with rackets and a ball       | теннис
4  | boxing~3                      | sport          | fighting with the fists              | бокс
5  | vertebrate                    | animal         | an animal with a backbone            | позвоночное
5  | mammal                        | vertebrate     | an animal that feeds milk            | млекопитающее | сүтқоректі
5  | carnivore                     | mammal         | a mammal that eats meat              | хищник
5  | dog~40                        | carnivore      | an animal that barks                 | собака | ит
5  | cat~30, true cat              | carnivore      | an animal that purrs                 | кошка | мысық
5  | bear~20                       | carnivore      | a big heavy animal                   | медведь | аю
5  | polar bear                    | bear           | a white bear of the Arctic           | белый медведь
5  | alpaca                        | mammal         | a woolly animal of the Andes
5  | bird~30                       | vertebrate     | an animal with feathers and wings    | птица | құс
5  | crane#1~2                     | bird           | a wading bird with long legs         | журавль
5  | bacterium                     | organism       | a tiny organism                      | бактерия
5  | wing                          | animal         | a part of a bird that lets it fly
6  | instrumentality               | artifact       | a thing that serves an end
6  | vehicle~20                    | instrumentality | a thing that carries people         | транспортное средство~3, средство~1 | көлік
6  | motor vehicle                 | vehicle        | a vehicle with an engine             | автомобиль
6  | car~50                        | motor vehicle  | a motor vehicle with four wheels     | машина, автомобиль | көлік
6  | truck~10                      | motor vehicle  | a motor vehicle for heavy goods      | грузовик
6  | motorcycle~5                  | motor vehicle  | a motor vehicle with two wheels      | мотоцикл
6  | device~20                     | instrumentality | a thing made for one purpose        | прибор | құрал
6  | crane#2~8                     | device         | a device that lifts heavy goods      | кран
6  | wing#2                        | artifact       | a part of a building
9  | mission#2                     | cognition      | a goal that somebody has
13 | hot dog                       | food           | a sausage in a bun
14 | mission~3                     | group          | a group sent abroad
15 | city~30                       | location       | a large town                         | город~5, градус~1 | қала
15 | Paris@~9                      | city           | the capital of France                | Париж
17 | planet~10                     | natural object | a large body that moves around a star | планета
17 | Asia@~7                       | natural object | the largest continent
18 | actor~4                       | causal agent   | a person who acts                    | актёр
18 | player~4                      | actor          | a person who takes part in a game    | игрок
18 | spiritual being               | cognition      | a being without a body
18 | angel~3                       | spiritual being | a messenger of God                  | ангел
3  | causal agent                  | entity         | anything that brings something about
3  | food                          | entity         | what living things eat               | еда
"""


def _names(column: str, default: str) -> str:
    """ "car~50, auto" -> "car~1~50|auto" for English, "машина, авто" -> "машина~3|авто~3" otherwise."""
    found = []
    for name in filter(None, (part.strip() for part in column.split(","))):
        name, _, uses = name.partition("~")
        name, _, number = name.partition("#")
        found.append(f"{name.removesuffix('@')}~{number or 1}~{uses or 0}" if default == "en" else f"{name}~{uses or default}")
    return "|".join(found)


def small_lexicon(classes: str = CLASSES) -> Lexicon:
    lines = [[field.strip() for field in line.split("|")] for line in classes.strip().splitlines()]
    first = {}
    for number, line in enumerate(lines):
        first.setdefault(line[1].split(",")[0].split("~")[0].split("#")[0].removesuffix("@"), number)
    parents = [first[line[2]] if line[2] else None for line in lines]
    below = [0] * len(lines)
    for parent in parents:
        while parent is not None:
            below[parent] += 1
            parent = parents[parent]
    rows = []
    for line, parent, count in zip(lines, parents, below):
        file, english, _, gloss, russian, kazakh = (*line, "", "")[:6]
        above = "" if parent is None else str(parent)
        size = "" if "@" in english else str(count)
        rows.append("\t".join([file, above, size, _names(english, "en"), gloss, _names(russian, "3"), _names(kazakh, "3")]))
    return Lexicon(rows)


def sense(lexicon: Lexicon, name: str, number: int = 0) -> int:
    """The row of a class by its English name."""
    return [row for row, names in enumerate(lexicon.names["en"]) if names[0] == name][number]


def word_vectors(texts: list[str], **_kwargs) -> np.ndarray:
    """In place of a text encoder: texts with the same words get similar vectors."""
    vectors = np.zeros((len(texts), 256))
    for row, text in enumerate(texts):
        for word in text.lower().replace(".", " ").replace(",", " ").split():
            if len(word) > 3:
                vectors[row, zlib.crc32(word.rstrip("s").encode()) % 256] += 1
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
