"""Reads uploaded papers in the background, so the web page never freezes.

Every paper moves through: waiting -> reading -> indexing -> analysing -> ready (or failed).
If the app is closed half-way, the paper starts again the next time the app opens.
"""
import json
import logging
import queue
import threading

from . import config, extract
from .database import connect
from .language_models import embed
from .pdf_reader import UnreadablePDF, read_pdf
from .search import make_passages, passage_text

jobs = queue.Queue()
log = logging.getLogger("workspace")


def pdf_path(paper):
    return config.DATA / "papers" / str(paper["user_id"]) / f"{paper['file_hash']}.pdf"


def _status(paper_id, status, problem=""):
    with connect() as db:
        db.execute("UPDATE papers SET status = ?, problem = ? WHERE id = ?", (status, problem, paper_id))


def process(paper_id):
    """Take one paper through the whole pipeline."""
    with connect() as db:
        paper = db.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
    if not paper:
        return
    try:
        _status(paper_id, "reading")
        content = read_pdf(pdf_path(paper))
        _status(paper_id, "indexing")
        save_text(paper_id, content)
        build_index(paper_id)
        _status(paper_id, "analysing")
        extract.analyse(paper_id)
        _status(paper_id, "ready")
    except UnreadablePDF as error:
        _status(paper_id, "failed", str(error))
    except Exception:
        with connect() as db:
            if not db.execute("SELECT 1 FROM papers WHERE id = ?", (paper_id,)).fetchone():
                return                                # it was deleted while it was being read
        log.exception("Paper %s could not be processed", paper_id)
        _status(paper_id, "failed", "Something went wrong while reading this paper. Press Try again.")


def save_text(paper_id, content):
    """Store the sentences and references. Details the user (or the sample list) already filled in are kept."""
    with connect() as db:
        for table in ("sentences", "passages", "reference_entries"):
            db.execute(f"DELETE FROM {table} WHERE paper_id = ?", (paper_id,))
        paper = db.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not json.loads(paper["authors"]) and not paper["year"]:
            db.execute("UPDATE papers SET title = ?, authors = ?, year = ? WHERE id = ?",
                       (content.title[:300], json.dumps(content.authors), content.year, paper_id))
        db.execute("UPDATE papers SET pages = ? WHERE id = ?", (content.pages, paper_id))
        db.executemany("INSERT INTO sentences (paper_id, position, page, section, text, boxes) VALUES (?,?,?,?,?,?)",
                       [(paper_id, i, s.page, s.section, s.text, json.dumps(s.boxes)) for i, s in enumerate(content.sentences)])
        db.executemany("INSERT INTO reference_entries (paper_id, position, text) VALUES (?,?,?)",
                       [(paper_id, i, text) for i, text in enumerate(content.references)])


def build_index(paper_id):
    """Cut the paper into passages and store each one twice: as words and as a meaning vector."""
    with connect() as db:
        title = db.execute("SELECT title FROM papers WHERE id = ?", (paper_id,)).fetchone()["title"]
        rows = db.execute("SELECT * FROM sentences WHERE paper_id = ? ORDER BY position", (paper_id,)).fetchall()
    sentences = [Row(r) for r in rows]
    passages = [{"title": title, "section": sentences[a].section, "page": sentences[a].page, "first": a, "last": b,
                 "text": " ".join(s.text for s in sentences[a:b + 1])} for a, b in make_passages(sentences)]
    vectors = embed([passage_text(p) for p in passages])
    with connect() as db:
        db.execute("DELETE FROM passages WHERE paper_id = ?", (paper_id,))
        for p, vector in zip(passages, vectors):
            new = db.execute("INSERT INTO passages (paper_id, section, page, first, last, text, vector) VALUES (?,?,?,?,?,?,?)",
                             (paper_id, p["section"], p["page"], p["first"], p["last"], p["text"], vector.tobytes()))
            db.execute("INSERT INTO passage_words (rowid, title, section, text) VALUES (?,?,?,?)",
                       (new.lastrowid, title, p["section"], p["text"]))


class Row:
    """Lets a database row be used as row.text instead of row["text"]."""
    def __init__(self, row):
        self.__dict__.update(dict(row))


def add(paper_id):
    _status(paper_id, "waiting")
    jobs.put(paper_id)


def start():
    """Start the background thread and pick up any paper that was left unfinished."""
    def loop():
        while True:
            process(jobs.get())
            jobs.task_done()

    with connect() as db:
        unfinished = db.execute("SELECT id FROM papers WHERE status NOT IN ('ready', 'failed') ORDER BY id").fetchall()
    for row in unfinished:
        jobs.put(row["id"])
    threading.Thread(target=loop, daemon=True, name="paper-worker").start()
