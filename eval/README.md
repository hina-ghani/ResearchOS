# How the results were measured

There are two tests. Both run the app's real code on a throw-away library, never on your own papers.

## 1. The main test: QASPER

[QASPER](https://aclanthology.org/2021.naacl-main.365/) is a public benchmark made for exactly this problem. People who work in the field wrote
questions about real research papers, and other people marked the paragraphs that contain each answer. The paper about it is in the sample library.

- **What is counted:** each question belongs to one paper, and the app searches in that paper. Is a marked paragraph among the first five passages it shows? A passage counts if it covers at least half of a marked
  paragraph, or if at least half of the passage is marked text.
- **Baseline:** ordinary keyword search (BM25, built into SQLite) over exactly the same passages.
- **No peeking:** all settings were chosen on part of the "dev" half (60 papers for the search, 91 for the evidence limit). The "test" half was used
  only for the final numbers.
- **Left out:** questions whose answer is only in a figure or table, and questions where the people disagreed about whether an answer exists.

```
python eval/qasper_test.py             40 papers, about 3 minutes, needs the internet once
python eval/qasper_test.py --all       all 416 papers, about half an hour
python eval/qasper_test.py --old-model the same with the model named in the project proposal
```

Run these with the app's own Python: `.venv\Scripts\python eval\qasper_test.py` on Windows, `.venv/bin/python eval/qasper_test.py` on a Mac or Linux.

## 2. The small test: the sample library

`questions.json` holds 95 questions about the ten sample papers: 71 that the papers answer and 24 that they do not. Half of the answerable ones avoid the
paper's own words ("everyday"), the others use them ("exact"). A passage counts only if it contains one of the listed sentences.

These questions and their expected sentences were drafted with an AI assistant before any search result was looked at, and a script checked that every
expected sentence really is in its paper. Read through them yourself before you call them checked. Because the set is small, treat its percentages as rough.

```
python eval/library_test.py
```

## Good to know

Percentages can move by a point or so on another computer, because processors round the compressed models slightly differently.
