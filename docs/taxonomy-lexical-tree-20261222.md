# One tree per collection

Date: 2026-12-22

This note says how the build stage works now, what was measured and where it fails. How terms and the relations in the
texts are found is described in `taxonomy-text-first-method-20261222.md`; that version is commit `61905ab`. The older
design notes in this folder stay as history. To reproduce results obtained before this date, use commit `6cbc1b9`.

## 1. Why the method changed

The text-first version stored only what the documents say ("vehicles such as cars") and what the names show (`neural
network` is a `network`). Most of its edges are right, but texts rarely say how their topics relate to each other. On
260 terms of 120 encyclopedia articles it gave 42 separate trees and left 110 terms without any place.

What is missing is common knowledge: a cathedral is a building, a building is a structure. A lexical database has it.
The difficulty is to choose the right sense of every word and to show only the classes that help the reader.

## 2. Steps

| Step | Module |
|---|---|
| Terms: noun phrases, one label for all spellings | `term_extraction*.py`, `noun_phrases.py` |
| Relations that the texts state, head nouns | `relation_patterns.py`, `taxonomy_build/text_relations.py` |
| Possible senses of a term | `lexicon.py`, data in `app/resources` |
| The sense it has in these texts | `word_senses.py` |
| The tree | `taxonomy_build/lexical_tree.py` |
| Optional review by a language model, off by default | `taxonomy_build/llm_edge_judge.py` |

**Lexicon.** 85 thousand noun senses of Open English WordNet 2026 with their classes, definitions and usage examples.
Russian and Kazakh names come from Open Multilingual Wordnet and Wiktionary. A dictionary gives a translation, not a
sense, so an entry votes for the senses of its English words, and the text encoder compares the wording of the entry
with the definitions. Three tables next to `scripts/build_lexicon.py` repair what the sources get wrong:

- senses that WordNet keeps under a class nobody expects: a tooth under "bone", an alphabet under "database";
- how usual the senses of about 5,100 frequent nouns are. The counts of WordNet come from a small old corpus, and the
  dictionaries for the other languages have none: they give «среда» first as Wednesday and «режим» as a government;
- Russian and Kazakh names of common classes.

A language model reviewed the 3,300 most used classes and the senses of these nouns, a person did not. The result is
three tables that can be read and corrected; no such model runs in the worker.
`app/resources/README.md` describes the file, its sources and its licence.

**Sense.** For every possible sense: how close its definition is to the sentences around the term, compared with how
close it is to all texts; how usual the sense is; how related it is to the likely senses of the terms in the same
chunks. The encoder is `intfloat/multilingual-e5-small`. Any other sentence-transformers model works without tuning,
because the similarities are brought to one scale.

**Tree.** Every term gets one parent:

1. A term of the lexicon goes under the classes of its sense. If no sense is sure enough, it goes under the lowest
   class that most of its senses share, or it is left out. Another term is its parent only if that
   term, in its own sense, is in the same category: `plant` the factory is no parent of `oak`.
2. A term that the lexicon does not know follows its head noun, or the class that the texts give it.
3. A longer term goes under the shorter one with the same head. A class that two documents state, or one document with
   a reliable pattern ("is a", "is a kind of", "like"), replaces a more general class. A single thing has no kinds:
   "Western Asia" is a place, not an "Asia".
4. A class that is no term is shown only if the texts use its name and it joins two members or more. Which classes are
   shown is an optimum: every node costs the information that its class does not give, an added class costs a fixed
   price. The tree is small, so the optimum is exact.
5. Below the root are at most 26 categories, such as "place" or "part of an organism", named in the language of the
   texts, and the few terms that belong to none of them, such as "object".

Terms that nothing can place are listed in the events of the job instead of being attached somewhere. Nodes deeper than
`max_depth` move up to the last allowed level; their evidence then names the class they were under (`through`).

## 3. Results

**How it was measured.** Three rounds on Wikipedia articles in English, Russian and Kazakh, 260 terms per language. For
every round the code was frozen first and new articles were fetched afterwards. The edges of the compared versions were
mixed with wrong pairs, shuffled and rated as right, debatable or wrong without showing where they came from; the median
of three raters counts. The raters are language models: the one that wrote this change and two others. They agree well
(kappa 0.68 to 0.79, none of the wrong pairs was called right), but **no person has checked the labels**. The first
rater had seen about 25 of the 1,480 ratings of another one before it finished.

Third round, 120 English, 79 Russian and 75 Kazakh articles:

| Language | Version | Trees | Terms left out | Edges right (95% interval) | Right or debatable | Terms with a right parent |
|---|---|---|---|---|---|---|
| English | text-first | 59 | 104 | 74% (65-80) | 88% | 30% |
| | this one | 1 | 2 | 73% (67-78) | 93% | 70% |
| Russian | text-first | 51 | 140 | 82% (71-89) | 91% | 24% |
| | this one | 1 | 7 | 76% (70-80) | 95% | 72% |
| Kazakh | text-first | 33 | 180 | 88% (77-94) | 94% | 16% |
| | this one | 1 | 20 | 77% (71-82) | 93% | 70% |
| All | text-first | 143 | 424 | 79% (73-83) | 90% | 23% |
| | this one | 3 | 29 | 75% (72-78) | 94% | 71% |

An edge is about as reliable as before. Three times as many terms have a right parent, and all are in one tree. The table
leaves out the edges between the root and the categories. Whether a term is in the right branch at all was asked for 60
terms per language: right for 73%, right or debatable for 94%.

**Rounds.** Every round showed systematic errors, they were repaired, and the next round used new texts. On the texts of
the third round the version of the second one has 68% right edges and gives 63% of the terms a right parent; this version
has 75% and 71%. Between them: names of the categories, a review of the class hierarchy and of how usual the senses are,
abbreviations, Kazakh endings, and English words in small letters are no longer people or places.

**After the third round** 14 corrections were added (sound was a "property", voltage a "phenomenon"), single things
stopped being classes ("Asia > Western Asia"), Kazakh forms of Russian loanwords are found, and Russian names such as
«Древний Рим» are places instead of being left out. They answer errors that the round had shown, so the table does not
include them. On the 11 collections used for development the share of right edges stayed the same.

**What is still wrong.** In the third round 142 of 766 edges are debatable, mostly because the class is true but too
general or slightly off, and 49 are wrong. Most of those come from the wrong sense of a word ("winding" as an action,
"puppetry" as a pretence), some from a technical word that the dictionary lacks.

**A public benchmark.** TExEval-2 (English) gives a list of terms and no texts, so the method works without half of its
sources. F1 of the direct edges; the baseline links a term to every other term that its name starts or ends with:

| Gold standard | Terms | In the lexicon | Whole tree | Only terms with a parent in the list | Baseline |
|---|---|---|---|---|---|
| Environment, EuroVoc | 261 | 39% | 0.27 | 0.32 | 0.30 |
| Science, EuroVoc | 125 | 66% | 0.40 | 0.46 | 0.31 |
| Science, combined | 452 | 32% | 0.35 | 0.44 | 0.40 |
| Food, combined | 1,549 | 30% | 0.26 | 0.34 | 0.26 |
| Science, WordNet | 370 | 99% | 0.87 | 0.85 | 0.39 |
| Food, WordNet | 1,486 | 98% | 0.83 | 0.85 | 0.32 |

The last two were made from the database behind the lexicon and prove nothing. In the others the whole tree beats the
baseline once in four: it hangs every term without a parent in the list under the root, and that is rarely what the gold
standard says. Without these edges it is above the baseline in all four. Trained systems reach 0.32 to 0.52 on the
environment and the combined lists, as published.

**The score of the application** rose from 3.6-5.0 to 9.3-9.6 of 10. It describes the shape of the graph (one tree, few
terms left out), not whether the edges are true, so it cannot compare methods.

**Time and memory** on a laptop, 260 terms, terms stage and build stage: English 9 and 11 s, Russian 12 and 13 s, Kazakh
3 and 7 s; 1,000 English terms 12 and 20 s. The worker needs up to 2.1 GB instead of 1.2 GB, almost all of the
difference is the encoder.

## 4. What was tried and left out

| Idea | Result |
|---|---|
| Bigger encoders (e5-base, bge-m3, LaBSE, mpnet) | no better choice of senses once all their choices were labelled |
| An encoder trained for sense disambiguation, a model for textual entailment | no gain over the plain encoder |
| Hypernym chains in the descriptions of the senses | worse; usage examples are better |
| Links by similarity of terms, clustering | siblings look exactly like a class and its member |
| Hyperbolic embeddings | they are trained on pairs found in large corpora; one collection has far too few |
| Trained edge rankers | published gains are on lists of terms from the same database they were trained on |
| Topic models | they group terms by subject and do not say which one is the class |
| A small language model that builds the whole tree | published results fall apart above about a hundred terms |

The code of the earlier attempts (clustering, orphan linking, bridging, connectivity repair, synthetic parents, edge
ranker, cluster planner) is deleted: 40 modules, about 8,200 lines.

## 5. What changes for users

- `similarity_threshold` is still accepted and has no effect. `embedding` is another name of `hybrid`.
- `method_taxonomy=hearst` stores only the relations that the texts state.
- The encoder is downloaded on the first build, about 470 MB. Docker keeps it in the volume `models`. Without the
  encoder the build goes on, chooses the senses by frequency and neighbours, and writes a warning.
- `EMBEDDING_MODEL_NAME` in an old `.env` still points to the previous encoder. Remove the line to get the new one.
- A build of several hundred terms takes 10 to 20 seconds on a laptop. On a much slower processor keep it below the
  heartbeat of the RabbitMQ connection, 600 seconds, or lower `max_terms`.
- With `enforce_quality_gate=true` a build that misses the limits fails its job. Before, the job went on and ended as
  successful.
- The API counts, searches and exports for a version only the terms of the collection and the classes of this version.
- The web app shows a tree of more than 40 nodes one branch at a time.

## 6. Known limits

- The classes are those of a general dictionary. A technical term that is not in it gets its head noun or the statement
  of a text, or it is left out.
- A parent can be true and still too general for an expert: "human-made object > gearbox".
- One sense per term and collection. If a collection uses "cell" for both prisons and organisms, one of them is wrong.
- One parent per term, although "knife" is both a tool and a weapon.
- Kazakh has no tagger and the smallest dictionary, so its terms are noisier and more of them are placed wrongly.
- The names of classes in Russian and Kazakh were not checked by a native speaker.
- The language model reviewer is covered by tests with a mocked model only.
