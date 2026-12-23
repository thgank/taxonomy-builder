# lexicon.tsv.gz

85 thousand noun senses: which classes of things there are, which class belongs to which, and what they are
called in English, Russian and Kazakh. `app/pipeline/lexicon.py` reads it. Do not edit the file: change the
tables next to `scripts/build_lexicon.py` and build it again.

```bash
worker-service/.venv/bin/python scripts/build_lexicon.py   # downloads about 250 MB to data/lexicon_sources
```

One row per sense, seven columns separated by tabs. Rows refer to each other by their number, from 0.

| Column | Content |
|---|---|
| 1 | lexicographer file of WordNet, 3-28: the category of the sense |
| 2 | rows of the classes right above it, separated by commas |
| 3 | how many senses are below it; empty for a single thing such as Asia or Newton, which has no kinds |
| 4 | English names `name~number of the sense~uses in the tagged corpus~share`, separated by `\|`; what is not needed at the end is left out |
| 5 | definition, then sentences with the word in quotes |
| 6, 7 | Russian and Kazakh names `name~votes~share`, the most trusted first |

Only words that were reviewed have a share: how often the word has this sense, in percent, 0 if it is wrong or rare.

A dictionary entry that fits several senses is matched by its wording, with `intfloat/multilingual-e5-small`. Three
tables in `scripts/` correct the result:

| Table | Content |
|---|---|
| `lexicon_corrections.tsv` | senses that WordNet puts under a class readers do not expect: a seed under "ovule" |
| `lexicon_class_names.tsv` | Russian and Kazakh names of common classes |
| `lexicon_usual_senses.tsv` | how usual the senses of frequent nouns are in non-fiction, in the three languages |

The tables were written and reviewed with the help of a language model, not by native speakers or lexicographers.
Expect mistakes, mostly in Kazakh, and correct them there.

## Sources and licences

| Source | Used for | Licence |
|---|---|---|
| [Open English WordNet 2026](https://github.com/globalwordnet/english-wordnet) | senses, definitions, hierarchy | CC BY 4.0 |
| [WordNet 3.0](https://wordnet.princeton.edu/), Princeton University | uses in the tagged corpus | WordNet licence, below |
| [Open Multilingual Wordnet](https://github.com/omwn/omw-data), Wiktionary tables | Russian and Kazakh names | CC BY-SA 3.0 |
| [Wiktionary](https://www.wiktionary.org/) in the extracts of [kaikki.org](https://kaikki.org/) | Russian and Kazakh names | CC BY-SA 4.0 |

The sources were filtered, matched to each other and corrected as described in `scripts/build_lexicon.py`.
The result contains data of Wiktionary, so **lexicon.tsv.gz is shared under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)**. This does not concern the code of the repository.

> WordNet Release 3.0. This software and database is being provided to you, the LICENSEE, by Princeton
> University under the following license. By obtaining, using and/or copying this software and database, you
> agree that you have read, understood, and will comply with these terms and conditions.: Permission to use,
> copy, modify and distribute this software and database and its documentation for any purpose and without fee
> or royalty is hereby granted, provided that you agree to comply with the following copyright notice and
> statements, including the disclaimer, and that the same appear on ALL copies of the software, database and
> documentation, including modifications that you make for internal use or for distribution. WordNet 3.0
> Copyright 2006 by Princeton University. All rights reserved. THIS SOFTWARE AND DATABASE IS PROVIDED "AS IS"
> AND PRINCETON UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR IMPLIED. BY WAY OF EXAMPLE, BUT
> NOT LIMITATION, PRINCETON UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES OF MERCHANTABILITY OR FITNESS FOR
> ANY PARTICULAR PURPOSE OR THAT THE USE OF THE LICENSED SOFTWARE, DATABASE OR DOCUMENTATION WILL NOT INFRINGE
> ANY THIRD PARTY PATENTS, COPYRIGHTS, TRADEMARKS OR OTHER RIGHTS. The name of Princeton University or
> Princeton may not be used in advertising or publicity pertaining to distribution of the software and/or
> database. Title to copyright in this software, database and any associated documentation shall at all times
> remain with Princeton University and LICENSEE agrees to preserve same.
