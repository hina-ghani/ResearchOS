"""Answer a question from the user's own papers, or say that the evidence is not there.

1. If the question names something that appears nowhere in the papers, the app says exactly that.
2. search.py finds the five best passages, and the precise model scores every sentence in them.
3. If even the best score is too low, the app says there is no clear answer instead of guessing.
4. Otherwise it shows the best sentences as quotations. With a language model key it also writes a
   short answer, and llm.py checks that every quotation the model gives really is in the paper.
"""
import json
import re

from . import llm
from .language_models import relevance
from .search import search

# Chosen on the practice questions only (see eval/README.md). Higher = refuses more often.
ENOUGH_EVIDENCE = -4.0
SHOW_WITHIN = 4.0        # other sentences are highlighted only if they score close to the best one


def answer(db, user_id, question, paper_ids=None):
    passages = search(db, user_id, question, "best", 5, paper_ids)
    for passage in passages:
        passage["sentences"] = [dict(r) for r in db.execute(
            "SELECT id AS sentence_id, paper_id, page, section, text FROM sentences WHERE paper_id = ? AND position BETWEEN ? AND ?",
            (passage["paper_id"], passage["first"], passage["last"]))]
    sentences = list({s["sentence_id"]: s for p in passages for s in p["sentences"]}.values())
    for sentence, score in zip(sentences, relevance(question, [s["text"] for s in sentences])):
        sentence["score"] = score
    best = max([p["score"] for p in passages] + [s["score"] for s in sentences], default=-99)
    missing = missing_names(db, user_id, question, paper_ids)
    result = {"question": question, "found": best >= ENOUGH_EVIDENCE and not missing, "missing": missing,
              "text": "", "quotes": [], "made_by": "quotations", "notice": ""}

    if result["found"]:
        ranked = sorted(sentences, key=lambda s: -s["score"])
        result["quotes"] = [s for s in ranked[:3] if s["score"] >= ranked[0]["score"] - SHOW_WITHIN]
        if llm.available():
            try:
                result.update(llm.write_answer(question, passages, sentences))
            except llm.LLMProblem as problem:
                result["notice"] = f"{problem} Showing the best passages instead."

    strong = {s["sentence_id"] for s in result["quotes"]}
    result["quotes"] = [{k: s[k] for k in ("sentence_id", "paper_id", "page", "section", "text")} for s in result["quotes"]]
    result["passages"] = [{"paper_id": p["paper_id"], "title": p["title"], "section": p["section"], "page": p["page"],
                           "sentences": [{"sentence_id": s["sentence_id"], "page": s["page"], "text": s["text"], "strong": s["sentence_id"] in strong}
                                         for s in p["sentences"]]} for p in passages]
    return result


def missing_names(db, user_id, question, paper_ids=None):
    """Names in the question, such as "Urdu" or "GPT-4", that appear nowhere in the papers being searched."""
    words = re.findall(r"[^\W_][\w-]*", question)
    names = [w for i, w in enumerate(words) if re.search(r"[A-Z]", w) and w != "I" and (i > 0 or re.search(r"[A-Z0-9].*[A-Z0-9]", w))]
    if not names:
        return []
    words_in_papers = set()
    for paper in db.execute("SELECT id, title, authors FROM papers WHERE user_id = ?", (user_id,)).fetchall():
        if not paper_ids or paper["id"] in paper_ids:
            words_in_papers |= _word_forms(" ".join([paper["title"], *json.loads(paper["authors"])]))
            for row in db.execute("SELECT text FROM sentences WHERE paper_id = ?", (paper["id"],)):
                words_in_papers |= _word_forms(row["text"])
    known = " " + " ".join(words_in_papers)
    return [name for name in dict.fromkeys(names) if " " + _plain(name).rstrip("s") not in known]     # a word may go on: "BERT", "BERTs"


def _plain(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _word_forms(text):
    """All words of a text, and each pair written as one word, so "GPT-4", "GPT 4" and "GPT4" count as the same."""
    words = [_plain(w) for w in re.split(r"[\s/]+", text)]
    return set(words) | {a + b for a, b in zip(words, words[1:])}
