"""The main test: questions that researchers wrote about real papers (the public QASPER benchmark).

For every question, people marked the paragraphs that contain the answer. The test asks: does the app
put a marked paragraph among its first five passages? All methods search exactly the same passages.

    python eval/qasper_test.py                 40 papers, about 3 minutes
    python eval/qasper_test.py --all           all 416 papers, about half an hour
    python eval/qasper_test.py --old-model     the same with the meaning model named in the project proposal

The "dev" half was used to choose the settings, the "test" half only for the final numbers.
"""
import argparse
import io
import json
import random
import re
import statistics
import tarfile
import time

import httpx
from common import METHODS, config, database, difference, empty_library, save, share

from app import answers, language_models, worker
from app.pdf_reader import Paper, Sentence, _split_sentences
from app.search import search

FILES = {"dev": "qasper-train-dev-v0.3.tgz", "test": "qasper-test-and-evaluator-v0.3.tgz"}
ADDRESS = "https://qasper-dataset.s3.us-west-2.amazonaws.com/"
OLD_MODEL = "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/main/"
CACHE = config.ROOT / "data" / "benchmark"


def download(address, path):
    if not path.exists():
        print("Downloading", address)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(httpx.get(address, follow_redirects=True, timeout=300).raise_for_status().content)
    return path


def load(split, count):
    archive = download(ADDRESS + FILES[split], CACHE / FILES[split])
    with tarfile.open(fileobj=io.BytesIO(archive.read_bytes())) as tar:
        papers = json.load(tar.extractfile(f"qasper-{split}-v0.3.json"))
    names = sorted(papers)
    random.Random(7).shuffle(names)
    return [papers[n] for n in names[:count or None]]


def average(numbers):
    return round(100 * statistics.mean(numbers), 1)


def tidy(text):
    return re.sub(r"\s+", " ", text).strip()


def add_paper(paper):
    """Put one benchmark paper into the library through the app's own code. Returns its id and which paragraph each sentence is from."""
    paragraphs = [("Abstract", paper["abstract"])] + [(s["section_name"] or "Text", p) for s in paper["full_text"] for p in s["paragraphs"] if p.strip()]
    sentences, origin = [], []
    for number, (section, text) in enumerate(paragraphs):
        for piece in _split_sentences([(c, 1, i) for i, c in enumerate(text)]):
            if words := tidy("".join(c for c, _, _ in piece)):
                sentences.append(Sentence(words, 1, section, []))
                origin.append(number)
    with database.connect() as db:
        paper_id = db.execute("INSERT INTO papers (user_id, title, filename, file_hash) VALUES (1, ?, '', ?)", (paper["title"], str(random.random()))).lastrowid
    worker.save_text(paper_id, Paper(title=paper["title"], pages=1, sentences=sentences))
    worker.build_index(paper_id)
    return paper_id, sentences, origin, {tidy(text): n for n, (_, text) in enumerate(paragraphs)}


def is_right(passage, sentences, origin, marked, lengths):
    """The passage covers at least half of a marked paragraph, or at least half of the passage is marked text."""
    words, total = {}, 0
    for i in range(passage["first"], passage["last"] + 1):
        n = len(sentences[i].text.split())
        total += n
        words[origin[i]] = words.get(origin[i], 0) + n
    return any(words.get(m, 0) >= min(lengths[m], total) / 2 for m in marked)


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--split", choices=FILES, default="test")
    options.add_argument("--papers", type=int, default=40)
    options.add_argument("--all", action="store_true")
    options.add_argument("--old-model", action="store_true")
    options = options.parse_args()
    if options.old_model:
        folder = CACHE / "all-MiniLM-L6-v2"
        download(OLD_MODEL + "onnx/model_quantized.onnx", folder / "meaning.onnx")
        download(OLD_MODEL + "tokenizer.json", folder / "meaning-tokenizer.json")
        language_models.MEANING_MODEL.update(folder=folder, read="average", question_prefix="")
    papers = load(options.split, 0 if options.all else options.papers)
    empty_library()
    found = {m: [] for m in METHODS}
    possible = []                                     # how many passages of the paper would be right, for each question
    refused = {"answer is in the paper": [], "answer is not in the paper": []}
    started = time.time()
    for number, paper in enumerate(papers, 1):
        paper_id, sentences, origin, paragraph = add_paper(paper)
        lengths = {n: sum(len(s.text.split()) for s, o in zip(sentences, origin) if o == n) for n in set(origin)}
        with database.connect() as db:
            for item in paper["qas"]:
                replies = [a["answer"] for a in item["answers"]]
                question = item["question"].strip()
                if all(r["unanswerable"] for r in replies):
                    refused["answer is not in the paper"].append(not answers.answer(db, 1, question, [paper_id])["found"])
                    continue
                marked = {paragraph[tidy(e)] for r in replies for e in r["evidence"] if tidy(e) in paragraph}
                if not marked or any(r["unanswerable"] for r in replies):
                    continue                          # answer only in a figure or table, or the people disagreed
                possible.append(sum(is_right(p, sentences, origin, marked, lengths) for p in db.execute("SELECT first, last FROM passages WHERE paper_id = ?", (paper_id,))))
                for method in METHODS:
                    passages = search(db, 1, question, method, 5, [paper_id])
                    found[method].append([is_right(p, sentences, origin, marked, lengths) for p in passages])
                refused["answer is in the paper"].append(not answers.answer(db, 1, question, [paper_id])["found"])
        if number % 10 == 0:
            print(f"{number} of {len(papers)} papers, {time.time() - started:.0f} seconds", flush=True)

    questions = len(found["best"])
    top5 = {m: [any(r) for r in rows] for m, rows in found.items()}
    results = {"benchmark": f"QASPER {options.split}", "papers": len(papers), "questions": questions, "meaning_model": "all-MiniLM-L6-v2 (old)" if options.old_model else "snowflake-arctic-embed-xs",
               "right passage in the first five (%)": {m: share(top5[m]) for m in METHODS},
               "right passage first (%)": {m: share(any(r[:1]) for r in rows) for m, rows in found.items()},
               "gain over keyword search": difference(top5["keyword"], top5["best"]),
               "Precision@5 (%)": {m: average(sum(r) / 5 for r in rows) for m, rows in found.items()} | {"highest possible": average(min(n, 5) / 5 for n in possible)},
               "mean reciprocal rank (%)": {m: average(1 / (r.index(True) + 1) if any(r) else 0 for r in rows) for m, rows in found.items()},
               "right passages per question": {"middle value": statistics.median(possible), "one or two (%)": share(n in (1, 2) for n in possible), "none (%)": share(n == 0 for n in possible)},
               "said there is no clear answer (%)": {k: share(v) for k, v in refused.items()}, "questions without an answer": len(refused["answer is not in the paper"])}
    print(f"\n{results['benchmark']}: {questions} questions about {len(papers)} papers, meaning model {results['meaning_model']}")
    for method, name in METHODS.items():
        print(f"  {name:32} right passage in first five {share(top5[method]):5}%   first {results['right passage first (%)'][method]:5}%")
    print(f"  Precision@5: {results['Precision@5 (%)']}   Mean reciprocal rank: {results['mean reciprocal rank (%)']}")
    gain = results["gain over keyword search"]
    print(f"  Gain over keyword search: {gain['points']} points (95% interval {gain['from']} to {gain['to']})")
    print(f"  Said there is no clear answer: {results['said there is no clear answer (%)']}")
    save(f"qasper-{options.split}{'' if options.all else f'-{len(papers)}-papers'}{'-old-model' if options.old_model else ''}.json", results)


if __name__ == "__main__":
    main()
