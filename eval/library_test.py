"""The small test: 95 questions about the ten sample papers in this project. Works offline, about one minute.

71 questions have an answer in the papers. For each one, questions.json lists the exact sentences that answer it,
and a passage counts as right only if it contains one of them. 24 questions have no answer in the papers.
About half of the answerable questions avoid the paper's own words ("everyday"), the others use them ("exact").

    python eval/library_test.py                the 67 "test" questions
    python eval/library_test.py --split dev    the 28 practice questions, used to choose the settings
"""
import argparse
import hashlib
import json

from common import HERE, METHODS, config, database, empty_library, save, share

from app import answers, worker
from app.search import search


OWN = "the paper's words"


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--split", choices=("test", "dev"), default="test")
    options.add_argument("--show-misses", action="store_true")
    options = options.parse_args()
    questions = [q for q in json.loads((HERE / "questions.json").read_text(encoding="utf-8")) if q["split"] == options.split]

    empty_library()
    ids = {}
    for item in json.loads((config.SAMPLES / "library.json").read_text(encoding="utf-8")):
        content = (config.SAMPLES / item["file"]).read_bytes()
        paper = {"user_id": 1, "file_hash": hashlib.sha256(content).hexdigest()}
        worker.pdf_path(paper).parent.mkdir(parents=True, exist_ok=True)
        worker.pdf_path(paper).write_bytes(content)
        with database.connect() as db:
            ids[item["file"]] = db.execute("INSERT INTO papers (user_id, title, authors, year, filename, file_hash) VALUES (1,?,?,?,?,?)",
                                           (item["title"], json.dumps(item["authors"]), item["year"], item["file"], paper["file_hash"])).lastrowid
        worker.process(ids[item["file"]])

    answerable = [q for q in questions if q["paper"]]
    with database.connect() as db:
        found = {}
        for method in METHODS:
            for q in answerable:
                passages = search(db, 1, q["question"], method, 5)
                right = [p["paper_id"] == ids[q["paper"]] and any(a in p["text"] for a in q["answers"]) for p in passages]
                found[method, q["id"]] = right
                if options.show_misses and method == "best" and not any(right):
                    print("MISSED", q["question"], "|", passages[0]["title"][:30], "|", passages[0]["text"][:160])
        no_answer = {q["id"]: not answers.answer(db, 1, q["question"])["found"] for q in questions}

    def table(chosen):
        return {m: {"right passage in the first five (%)": share(any(found[m, q["id"]]) for q in chosen), "right passage first (%)": share(any(found[m, q["id"]][:1]) for q in chosen)} for m in METHODS}

    results = {"questions": len(answerable), "all": table(answerable), "everyday words": table([q for q in answerable if q["wording"] == "everyday"]),
               OWN: table([q for q in answerable if q["wording"] == "exact"]),
               "said there is no clear answer (%)": {"answer is in the papers": share(no_answer[q["id"]] for q in answerable), "answer is not in the papers": share(no_answer[q["id"]] for q in questions if not q["paper"])},
               "not refused": [q["question"] for q in questions if not q["paper"] and not no_answer[q["id"]]]}
    print(f"\n{len(answerable)} answerable questions about 10 papers ({options.split})")
    for method, name in METHODS.items():
        print(f"  {name:32} in first five {results['all'][method]['right passage in the first five (%)']:5}%   everyday words {results['everyday words'][method]['right passage in the first five (%)']:5}%   the paper's words {results[OWN][method]['right passage in the first five (%)']:5}%")
    print("  Said there is no clear answer:", results["said there is no clear answer (%)"], "\n  Should have refused:", results["not refused"])
    save(f"library-{options.split}.json", results)


if __name__ == "__main__":
    main()
