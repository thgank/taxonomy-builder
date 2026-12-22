# Text-first taxonomy method

Date: 2026-12-22

> The build stage has changed since: see `taxonomy-lexical-tree-20261222.md`. Steps 1 to 4 of section 2 still find the
> terms and the relations that the texts state. The stages of section 5 are deleted. The numbers belong to commit `61905ab`.

This note records why the terms and build stages were rewritten, what the new method does and what was
measured. The earlier design notes in this folder describe the previous method and stay as history. To
reproduce results obtained before this date, use commit `6cbc1b9`.

## 1. What was wrong

| Finding in the previous version | Consequence |
|---|---|
| spaCy models were not installed locally and `load_spacy` returned `None` silently | the April runs had no part-of-speech information and stored terms such as `step missing`, `coin still`, `url https` |
| with the models installed, as in the Docker image, lemmatized labels were searched literally in the raw text | almost every term was lost: 4 concepts and 1 edge from 200 documents |
| `quality_score_10` rates that result higher than any other run on the same documents (6.4) | the score cannot be used alone to compare methods |
| Russian with its spaCy model called `noun_chunks`, which spaCy does not implement for Russian | the terms stage failed |
| fuzzy string deduplication | merged opposites: supervised / unsupervised learning, encoder / decoder, hypertension / hypotension |
| links by embedding similarity (clustering, orphan linking, bridging, connectivity repair) | similar terms were stored as parent and child; two siblings look exactly like a class and its member |
| hub trimming moved extra children to another parent | children ended under parents that no text mentions with them |
| duplicate edges after post-processing | `UniqueViolation` on `taxonomy_edges`, the job failed on one of the two reference corpora |

## 2. Method

Every edge now comes from the documents or from the term itself. Nothing is added to improve a metric.

1. **Noun phrases** (`noun_phrases.py`). One part-of-speech pass over the chunks, without parser and NER. Kazakh
   has no spaCy model, so its phrases are cut by stopwords and noun endings.
2. **Terms** (`term_extraction_methods.py`). Inflected forms, hyphenated spellings and abbreviations are one term:
   `LLMs` = `large language model`. Labels are dictionary forms.
3. **Choice of terms** (`term_extraction_scoring.py`). Spread over the documents, concentration in some of them
   (residual IDF), and links to other chosen terms: a class with members in the text matters more than a frequent word.
4. **Relations** (`relation_patterns.py`, `taxonomy_build/text_relations.py`). Hearst patterns are matched over whole
   noun phrases, so they never cut a term in half. A longer term goes under the shorter one with the same head:
   `neural network` under `network`. Each pattern edge keeps the sentence it was found in. Its score is the share of
   right pairs measured for the pattern, raised when several documents agree.
5. **Shape**. Duplicates, cycles and levels below `max_depth` are removed once, at the end. So is an edge implied by a
   longer path, unless that path has a less reliable step.

The same files with the same parameters give the same terms and edges. Documents are read in the order of their names,
not of their random ids; checked with three runs on each of three corpora, with new ids and hash seeds every time.

## 3. Results

Parameters are those of the April runs, the LLM judge is off. PostgreSQL is real, stages are called directly, without
RabbitMQ. Times are for one run after another on the same laptop, PDF parsing included; only the longest run (632 s)
shared the laptop with other work.

| Documents | Version | Terms | Edges | Terms with an edge | Largest component | `quality_score_10` | Time | Peak memory |
|---|---|---|---|---|---|---|---|---|
| 200 Wikipedia articles, en | previous, no spaCy models (April) | 79 | 18 | 25 | 0.09 | 2.9 | 80 s | 3.0 GB |
|  | previous, models installed | 4 | 1 | 2 | 0.50 | 6.4 | 290 s | 2.0 GB |
|  | **new** | 260 | 158 | 194 | 0.13 | 5.6 | 18 s | 1.0 GB |
| 20 arXiv PDFs, en | previous, no spaCy models (April) | 87 | 22 | 24 | 0.17 | 3.0 | 124 s | 6.5 GB |
|  | previous, models installed | 7 | 2 | 4 | 0.29 | 5.0 | 632 s | 4.6 GB |
|  | **new** | 220 | 145 | 168 | 0.32 | 5.6 | 51 s | 1.1 GB |
| 50 Wikipedia articles, ru | previous, no spaCy models | 26 | 0 | 0 | 0.00 | 3.0 | 17 s | 3.1 GB |
|  | **new** | 260 | 53 | 85 | 0.02 | 4.0 | 11 s | 0.9 GB |
| 39 Wikipedia articles, kk | previous | 27 | 1 | 2 | 0.07 | 4.1 | 13 s | 1.9 GB |
|  | **new** | 260 | 38 | 71 | 0.02 | 3.7 | 3 s | 0.6 GB |

## 4. Precision on texts that were not used for tuning

178 Wikipedia articles in 6 English and 4 Russian topics were set aside before the method was tuned and were run once
with the frozen version. All 270 distinct edges of all versions were pooled, shuffled and labelled right, debatable or
wrong without showing which version produced them.

| Version | Language | Edges | Right | Debatable | Wrong | Precision, strict | Precision, debatable counted |
|---|---|---|---|---|---|---|---|
| previous, no spaCy models | en | 9 | 5 | 1 | 3 | 0.56 | 0.67 |
| previous, keyword parents switched on | en | 15 | 5 | 1 | 9 | 0.33 | 0.40 |
| previous, spaCy models installed | en | 4 | 4 | 0 | 0 | 1.00 | 1.00 |
| **new** | en | 140 | 96 | 17 | 27 | 0.69 | 0.81 |
| new, no spaCy models | en | 112 | 65 | 14 | 33 | 0.58 | 0.71 |
| previous, no spaCy models | ru | 2 | 0 | 0 | 2 | 0.00 | 0.00 |
| **new** | ru | 66 | 53 | 8 | 5 | 0.80 | 0.92 |

By source of the edge, English: head nouns 0.90 strict, patterns 0.60 strict.

How far these numbers go:

- One person's judgement (an AI assistant's), no second annotator.
- 95% intervals are wide: 0.60-0.76 for new English, 0.69-0.88 for new Russian.
- Parents from the keyword tables can be recognised by their names, so labelling was not fully blind for that version.
- Kazakh was not labelled.
- Recall was not measured, only the number of right edges.
- The parsing mistakes seen in this list were fixed afterwards (possessives, `species`, a list that runs into the next
  class, gender of Russian adjectives) and pattern scores were lowered to the measured rates. The table shows the
  version before that, so it is not an estimate for the final code.

## 5. Optional stages

These still exist and are off by default, because they add relations that no text supports: `ORPHAN_LINKING_ENABLED`,
`COMPONENT_BRIDGING_ENABLED`, `ANCHOR_BRIDGING_ENABLED`, `CONNECTIVITY_REPAIR_ENABLED`, `ORIENTATION_SANITY_ENABLED`,
synthetic parents. `method_taxonomy=embedding` still clusters embeddings; `hybrid` no longer does.

The LLM judge, the planner and these stages are covered by tests with a mocked model only. They were not run with
real models on the new graphs.

The job parameters `hearst_soft_mode`, `hearst_trigger_fallback_enabled` and `hearst_trigger_fallback_max_pairs` have
no effect any more.

## 6. Known limits

- The result is many small trees rather than one, because texts rarely say how their topics relate to each other. The
  largest component ratio stays between 0.02 and 0.33 here, so the quality gate (0.40 by default) warns on every build
  and with `enforce_quality_gate=true` fails it. Lower `QUALITY_MIN_LARGEST_COMPONENT_RATIO` before enforcing the gate.
- The number of children of a class is not capped: a class with fourteen stated members keeps all of them.
- A stage runs on the thread that talks to RabbitMQ. A slow language model (up to 24 calls of 45 seconds, each tried
  twice) can outlast the 600-second heartbeat, and the message is then delivered again. This was so before as well.
- Concepts created by synthetic parent induction stay in the collection until terms are extracted again.
- Most pattern edges rest on one sentence. A wrong or figurative sentence gives a wrong edge: "flour or other starches".
- Kazakh works without a tagger, so its terms are noisier than in the other two languages.
