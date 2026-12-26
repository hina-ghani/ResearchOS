"""Find the passages that answer a question.

keyword:  classic word matching (BM25). This is the baseline.
meaning:  compares the question with every passage by meaning (embeddings).
hybrid:   merges both rankings, so a passage found by either method gets a chance.
best:     hybrid, then a second model reads the top candidates closely and re-orders them.
"""
import re

import numpy as np

from .language_models import embed_question, relevance

CANDIDATES = 30          # how many passages each method may put forward
READ_CLOSELY = 20        # how many of them the second model reads
RANK_CONSTANT = 60       # standard value for merging rankings (reciprocal rank fusion)

STOPWORDS = set("""a an and are as at be been but by can could did do does for from had has have how in into is it its of on or
that the their them these they this to was we were what when where which who whom why will with would you your""".split())


def make_passages(sentences, longest=90):
    """Group neighbouring sentences of one section into passages of up to about 90 words.

    The last sentence of a passage is repeated at the start of the next one, so an
    explanation that crosses the border is still found in one piece.
    """
    passages, group, words = [], [], 0

    def close():
        if group:
            passages.append((group[0], group[-1]))

    for i, sentence in enumerate(sentences):
        length = len(sentence.text.split())
        new_section = group and sentence.section != sentences[group[0]].section
        if new_section or (group and words + length > longest):
            close()
            carry = [] if new_section or len(group) < 2 else [group[-1]]
            group = carry
            words = sum(len(sentences[j].text.split()) for j in carry)
        group.append(i)
        words += length
    close()
    return passages


def _rows(db, ids):
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = db.execute(f"""SELECT passages.*, papers.title, papers.year FROM passages JOIN papers ON papers.id = paper_id
                          WHERE passages.id IN ({marks})""", ids).fetchall()
    found = {row["id"]: dict(row) for row in rows}
    return [found[i] for i in ids]


def _paper_filter(paper_ids):
    return (f" AND papers.id IN ({','.join('?' * len(paper_ids))})", list(paper_ids)) if paper_ids else ("", [])


def keyword_ids(db, user_id, question, limit=CANDIDATES, paper_ids=None):
    words = [w for w in re.findall(r"\w+", question.lower()) if w not in STOPWORDS]
    if not words:
        return []
    extra, values = _paper_filter(paper_ids)
    rows = db.execute(f"""SELECT passage_words.rowid AS id FROM passage_words
                          JOIN passages ON passages.id = passage_words.rowid JOIN papers ON papers.id = paper_id
                          WHERE passage_words MATCH ? AND papers.user_id = ?{extra} ORDER BY bm25(passage_words) LIMIT ?""",
                      [" OR ".join(f'"{w}"' for w in words), user_id, *values, limit])
    return [row["id"] for row in rows]


def meaning_ids(db, user_id, question, limit=CANDIDATES, paper_ids=None):
    extra, values = _paper_filter(paper_ids)
    rows = db.execute(f"""SELECT passages.id, vector FROM passages JOIN papers ON papers.id = paper_id
                          WHERE papers.user_id = ?{extra}""", [user_id, *values]).fetchall()
    if not rows:
        return []
    vectors = np.frombuffer(b"".join(row["vector"] for row in rows), dtype=np.float32).reshape(len(rows), -1)
    closeness = vectors @ embed_question(question)
    return [rows[i]["id"] for i in np.argsort(-closeness)[:limit]]


def merge_rankings(*rankings):
    """Reciprocal rank fusion: being near the top of any list earns points; the points are added up."""
    points = {}
    for ranking in rankings:
        for place, item in enumerate(ranking, 1):
            points[item] = points.get(item, 0) + 1 / (RANK_CONSTANT + place)
    return sorted(points, key=points.get, reverse=True)


def passage_text(passage):
    """What the models read: the passage with its paper and section in front, so "our model" makes sense."""
    section = re.sub(r"^[\dA-Z]+(\.\d+)*\.?\s+", "", passage["section"])
    return f"{passage['title']}. {section}. {passage['text']}"


def search(db, user_id, question, mode="best", limit=5, paper_ids=None):
    """Return the best passages, most useful first."""
    if mode == "keyword":
        return _rows(db, keyword_ids(db, user_id, question, limit, paper_ids))
    if mode == "meaning":
        return _rows(db, meaning_ids(db, user_id, question, limit, paper_ids))
    merged = merge_rankings(keyword_ids(db, user_id, question, paper_ids=paper_ids),
                            meaning_ids(db, user_id, question, paper_ids=paper_ids))
    if mode == "hybrid":
        return _rows(db, merged[:limit])
    passages = _rows(db, merged[:READ_CLOSELY])
    for passage, score in zip(passages, relevance(question, [passage_text(p) for p in passages])):
        passage["score"] = score
    return sorted(passages, key=lambda p: -p["score"])[:limit]
