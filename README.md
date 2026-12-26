# AI Research Workspace

Upload research papers, ask questions and compare studies. **Every answer opens the page it came from**, with the sentence highlighted.
If the papers do not contain an answer, the app says so instead of guessing.

![A question on the left, the source page on the right with the sentence highlighted](docs/screenshots/ask.png)

It is made for students who are writing a literature review. It runs on your own computer: no account, no key and no internet needed after the first start.

## Run it

You need **Python 3.12, 3.13 or 3.14**. Python 3.15 is too new for one of the packages.

**Windows**

1. Press the green **Code** button on this page, then **Download ZIP**, and unzip it. (Or `git clone` this repository.)
2. If you have no Python: install it from [python.org/downloads/windows](https://www.python.org/downloads/windows/). Choose *Python 3.13*, "Windows installer (64-bit)".
3. Double-click **start-windows.bat**.

**Mac or Linux**

```
python3.13 start.py
```

The first start downloads about 50 MB of packages and takes a minute or two. After that it takes a few seconds. Your browser opens by itself.
If something is missing, the window tells you what to install.
Press **Try it with sample papers** to load ten real papers. They are ready in about half a minute.

## Try this first

1. **Ask** → "Does style-based fake news detection work?" → press the yellow label to see the sentence on its page.
2. **Ask** → "How accurate is fake news detection in Urdu?" → the app says that your papers never mention Urdu.
3. **Papers** → *Fake news detection* → tick all five → **Compare**. The app warns that the scores come from different datasets.
4. **Find gaps** → see what the authors themselves say is missing, with page numbers.
5. Drop `samples/live-demo/X-Fact.pdf` on the Papers page to watch a new paper being read.

## How it works

```mermaid
flowchart LR
  A[PDF] --> B[Sentences<br>with page and position]
  B --> C[Passages<br>of about 90 words]
  C --> D[Keyword index]
  C --> E[Meaning vectors]
  Q([Question]) --> D & E
  D & E --> F[Merge both rankings]
  F --> G[Close reading<br>of the best 20]
  G -->|clear evidence| H[Answer with quotations<br>linked to the page]
  G -->|weak evidence| I[No clear answer]
```

1. **Read.** `pdf_reader.py` turns the PDF into sentences and remembers where each one is printed. It follows the sections and leaves out page headers, tables and the reference list.
2. **Index.** Neighbouring sentences are grouped into passages. Each passage is stored as words (for keyword search) and as 384 numbers that stand for its meaning.
3. **Search.** A question goes to both indexes. The two rankings are merged, then a second small model reads the best 20 passages closely and puts them in order.
4. **Answer or decline.** The app shows the best passages and highlights the sentences that answer most directly. If the question names something that appears nowhere in the papers, or the best score is too low, it says there is no clear answer.
5. **Check.** The app also fills in nine details per paper (problem, method, datasets, metrics, limitations and so on). Each one is marked "Not checked yet" until you confirm, edit or reject it.

## Results

Tested on [QASPER](https://aclanthology.org/2021.naacl-main.365/), a public set of questions that people in the field wrote about real papers:
**1,164 questions about 416 papers**. The search looks inside the paper that the question is about, and the test is simple: is a right passage among the first five?

| Way of searching | Right passage in the first five | Right passage first |
|---|---|---|
| Keyword search (baseline) | 64.8% | 26.7% |
| Meaning search | 73.2% | 37.0% |
| Both combined | 74.7% | 36.1% |
| **Both combined + close reading (this app)** | **75.8%** | **38.1%** |

That is **11.0 points better than keyword search** (95% interval 8.6 to 13.4).

**Where it is weak:**

- Knowing when *not* to answer. It says "no clear answer" for 27.8% of the benchmark questions that really have no answer, and wrongly for 9.1% of those that do. In the small test with the sample papers it caught 12 of 16 such questions, because most of those are clearly off topic.
- If you already use the paper's exact words, plain keyword search is just as good or better.

**Speed**, on a computer with two processor cores and no graphics card: 2 to 3 seconds to read a paper, and about half a second per question, also with 200 papers in the library.
The proposal allows 3 seconds per search.

**The measures from the proposal.** It planned Precision@5 and mean reciprocal rank (MRR) on about 30 questions, with a Precision@5 of 0.70 as the target. In this much larger benchmark,
half of the questions have three right passages or fewer, so even a perfect search would reach only 0.64. The app reaches 0.26 (keyword search: 0.20) and an MRR of 0.52 (keyword search: 0.40).
The target can therefore not be checked with this benchmark, and the table above counts whether *at least one* right passage is there.

How the tests work, and how to run them yourself: [eval/README.md](eval/README.md).

### One thing that broke

The project proposal named the model all-MiniLM-L6-v2 for searching by meaning. On 172 practice questions it was no better than plain keyword search (59% against 62%).
It is a [general-purpose model](https://sbert.net/docs/pretrained_models.html). A model of the same size that is made for search (snowflake-arctic-embed-xs) reached 69%,
so the app uses that one. That is 10 points better than the first model (95% interval 2 to 17). The whole app went from 73% to 75% on the same questions.

## Optional: written answers

Without a key, the app answers with highlighted passages. With a key for a language model, it also writes short answers, summaries and comparisons.

1. Make a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).
2. Open the file `.env` in the project folder with Notepad (the first start creates it) and paste the key after `LLM_API_KEY=`.
3. Start the app again.

The model must copy a supporting quotation, and the app checks that the quotation really is in the paper. An answer whose quotations cannot be found is thrown away.
On Google's free tier, the text you send may be used to improve Google's products, so do not use it with unpublished papers. `.env` is listed in `.gitignore`, so the key never goes to GitHub.
Other services that speak the same format (Groq, OpenAI, or a local model through Ollama) should work too: change the address and model name in `.env`.
This part was tested with a small model on a local computer (Qwen 2.5, 1.5B). Read the first few answers critically when you connect another one.

## What is in the folders

| Where | What |
|---|---|
| `start.py`, `start-windows.bat` | install what is needed and start the app |
| `app/main.py` | the web server: one function per request |
| `app/pdf_reader.py` | PDF → sentences with page and position, sections, reference list |
| `app/language_models.py` | the two small models that run on your computer |
| `app/search.py` | keyword, meaning and combined search |
| `app/answers.py` | answers with quotations, or "no clear answer" |
| `app/extract.py`, `app/vocabulary.py` | summaries and the nine details |
| `app/compare.py` | comparison table and candidate gaps |
| `app/citations.py` | APA and BibTeX |
| `app/llm.py` | the optional language model and the quotation check |
| `app/accounts.py`, `app/database.py`, `app/worker.py` | sign-in, the SQLite database, reading papers in the background |
| `app/static/` | the page you see: HTML, CSS and JavaScript, no framework |
| `models/`, `samples/` | the two models and eleven open-licence papers |
| `eval/`, `tests/` | how the results were measured, and 37 automated tests |

Run the tests with `.venv\Scripts\python -m pytest` on Windows or `.venv/bin/python -m pytest` on a Mac or Linux.

## From the proposal to this version

This is the first working version of a final year project. All 14 functional requirements of the proposal work in this local version.
Some technology is simpler than planned, so that anyone can start it with one double-click:

| Planned | Used now | Why |
|---|---|---|
| React, TypeScript, Tailwind | HTML, CSS and JavaScript | nothing to build or install |
| PostgreSQL with pgvector | SQLite | one file, no database server |
| Redis with a worker | a background thread | no extra program to run |
| PyMuPDF and GROBID | pypdfium2 and own rules | a free licence, and no Java server |
| all-MiniLM-L6-v2 | snowflake-arctic-embed-xs | it found more right passages (see above) |
| Gemini for everything | Gemini is optional | the demo works without internet |

**Not done yet:** hosting on the internet, a usability study with students, and measuring the nine details against a hand-labelled set.

## Known limits

- English papers with selectable text. Scanned pages and the content of figures, tables and formulas are not read.
- The nine details are found with rules (signal phrases such as "we propose" or "limited to"). They work best on computing papers and need your check.
- Candidate gaps are only gaps between the papers you selected. Someone may already have filled them.

## Credits

Sample papers: [samples/ATTRIBUTION.md](samples/ATTRIBUTION.md) (CC BY 4.0). Models: [models/README.md](models/README.md) (Apache 2.0). Fonts: Atkinson Hyperlegible Next and STIX Two (Open Font License).
Benchmark: Dasigi et al. (2021), QASPER (CC BY 4.0). Code: [MIT licence](LICENSE). The first version was written with Claude, an AI assistant.
