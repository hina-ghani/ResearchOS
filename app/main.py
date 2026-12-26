"""The web server. Each function below answers one kind of request from the page in app/static.

Every request that touches papers, notes or comparisons first finds the signed-in user, and every
database query filters on that user's id, so nobody can open another person's work.
"""
import hashlib
import json
import mimetypes
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import accounts, answers, citations, compare, config, extract, llm, worker
from .database import connect, create_tables
from .language_models import embed
from .pdf_reader import page_image
from .search import search

COOKIE = "workspace_session"

# Some Windows computers are set to call these files "plain text". A browser then refuses to run them and the page stays empty.
for ending, kind in {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2"}.items():
    mimetypes.add_type(kind, ending)


@asynccontextmanager
async def on_start(_app):
    create_tables()
    worker.start()
    yield


app = FastAPI(title="AI Research Workspace", lifespan=on_start)


@app.middleware("http")
async def protect(request: Request, call_next):
    """Refuse changes that another website tries to send, and tell the browser to load nothing from outside."""
    if request.method not in ("GET", "HEAD") and request.url.path.startswith("/api/") and request.headers.get("x-workspace") != "1":
        return JSONResponse({"detail": "This request did not come from the app."}, status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(accounts.AccountProblem)
async def account_problem(_request, problem):
    return JSONResponse({"detail": str(problem)}, status_code=400)


def current_user(request: Request):
    user = accounts.who_is(request.cookies.get(COOKIE))
    if not user:
        raise HTTPException(401, "Sign in first.")
    return user


# ---------------------------------------------------------------- accounts

class SignUp(BaseModel):
    name: str = Field(max_length=80)
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class SignIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class Email(BaseModel):
    email: str = Field(max_length=200)


class Reset(SignIn):
    code: str = Field(max_length=20)


def _with_cookie(request, response, token):
    response.set_cookie(COOKIE, token, max_age=config.SESSION_DAYS * 86400, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    return {"ok": True}


@app.post("/api/sign-up")
def sign_up(data: SignUp, request: Request, response: Response):
    return _with_cookie(request, response, accounts.sign_up(data.name, data.email, data.password))


@app.post("/api/sign-in")
def sign_in(data: SignIn, request: Request, response: Response):
    return _with_cookie(request, response, accounts.sign_in(data.email, data.password))


@app.post("/api/guest")
def guest(request: Request, response: Response):
    return _with_cookie(request, response, accounts.guest())


@app.post("/api/sign-out")
def sign_out(request: Request, response: Response):
    accounts.sign_out(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.post("/api/forgot-password")
def forgot_password(data: Email):
    accounts.forgot_password(data.email)
    return {"ok": True}


@app.post("/api/reset-password")
def reset_password(data: Reset, request: Request, response: Response):
    return _with_cookie(request, response, accounts.reset_password(data.email, data.code, data.password))


@app.get("/api/me")
def me(user=Depends(current_user)):
    host = re.sub(r"^https?://([^/]+).*", r"\1", config.LLM_BASE_URL)
    return {"name": user["name"], "guest": user["email"] == accounts.GUEST_EMAIL,
            "language_model": {"name": llm.name(), "host": host} if llm.available() else None}


# ---------------------------------------------------------------- papers

def own_paper(db, user, paper_id):
    row = db.execute("SELECT * FROM papers WHERE id = ? AND user_id = ?", (paper_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, "This paper is not in your library.")
    return paper_card(row)


def paper_card(row):
    paper = {**dict(row), "authors": json.loads(row["authors"]), "tags": json.loads(row["tags"])}
    paper["name"] = citations.short_name(paper)
    for private in ("user_id", "file_hash"):
        paper.pop(private)
    return paper


@app.get("/api/papers")
def list_papers(user=Depends(current_user)):
    with connect() as db:
        papers = [paper_card(r) for r in db.execute("SELECT * FROM papers WHERE user_id = ? ORDER BY id DESC", (user["id"],))]
        checked = {r["paper_id"]: dict(r) for r in db.execute("""SELECT paper_id, SUM(value != '' OR status = 'rejected') AS found,
                   SUM(status != 'unverified') AS checked, SUM(status = 'verified') AS correct FROM fields GROUP BY paper_id""")}
        projects = [dict(r) for r in db.execute("SELECT id, name FROM projects WHERE user_id = ? ORDER BY name", (user["id"],))]
    for paper in papers:
        counts = checked.get(paper["id"], {})
        for name in ("found", "checked", "correct"):
            paper[name] = counts.get(name) or 0
    return {"papers": papers, "projects": projects}


def store_pdf(db, user_id, content, filename, project_id=None, details=None):
    """Save a PDF and put it in the queue. Returns its id, or raises if it is already in the library."""
    file_hash = hashlib.sha256(content).hexdigest()
    if db.execute("SELECT 1 FROM papers WHERE user_id = ? AND file_hash = ?", (user_id, file_hash)).fetchone():
        raise HTTPException(409, f"{filename} is already in your library.")
    details = details or {}
    paper_id = db.execute("""INSERT INTO papers (user_id, project_id, title, authors, year, venue, pages_cited, doi, tags, filename, file_hash)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                          (user_id, project_id, details.get("title") or Path(filename).stem, json.dumps(details.get("authors", [])), details.get("year"),
                           details.get("venue", ""), details.get("pages", ""), details.get("doi", ""), json.dumps(details.get("tags", [])),
                           filename, file_hash)).lastrowid
    path = worker.pdf_path({"user_id": user_id, "file_hash": file_hash})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return paper_id


@app.post("/api/papers")
def upload(file: UploadFile = File(), project_id: int | None = Form(None), user=Depends(current_user)):
    filename = Path(file.filename or "paper.pdf").name[:200]
    content = file.file.read(config.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(content) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"{filename} is larger than {config.MAX_UPLOAD_MB} MB.")
    if b"%PDF-" not in content[:1024]:
        raise HTTPException(415, f"{filename} is not a PDF file.")
    with connect() as db:
        if project_id is not None:
            own_project(db, user, project_id)
        paper_id = store_pdf(db, user["id"], content, filename, project_id)
    worker.add(paper_id)
    return {"id": paper_id}


@app.post("/api/samples")
def add_samples(user=Depends(current_user)):
    """Copy the ten open-licence papers in the samples folder into this user's library."""
    added = []
    with connect() as db:
        for item in json.loads((config.SAMPLES / "library.json").read_text(encoding="utf-8")):
            row = db.execute("SELECT id FROM projects WHERE user_id = ? AND name = ?", (user["id"], item["project"])).fetchone()
            project_id = row["id"] if row else db.execute("INSERT INTO projects (user_id, name) VALUES (?,?)", (user["id"], item["project"])).lastrowid
            try:
                added.append(store_pdf(db, user["id"], (config.SAMPLES / item["file"]).read_bytes(), Path(item["file"]).name, project_id, item))
            except HTTPException:
                pass                                  # already there
    for paper_id in added:
        worker.add(paper_id)
    return {"added": len(added)}


@app.get("/api/papers/{paper_id}")
def open_paper(paper_id: int, user=Depends(current_user)):
    with connect() as db:
        paper = own_paper(db, user, paper_id)
        paper["fields"] = [compare.field_with_sources(db, f) for name in extract.FIELDS
                           for f in db.execute("SELECT * FROM fields WHERE paper_id = ? AND name = ?", (paper_id, name))]
        paper["summary"] = []
        for row in db.execute("SELECT * FROM summaries WHERE paper_id = ? ORDER BY id", (paper_id,)):
            points = json.loads(row["points"])
            for point in points:
                point["sources"] = [dict(r) for i in point.pop("sentence_ids")
                                    for r in db.execute("SELECT id AS sentence_id, page, section FROM sentences WHERE id = ?", (i,))]
            paper["summary"].append({"heading": row["heading"], "points": points, "made_by": row["made_by"]})
        paper["references"] = [{"text": r["text"], **citations.read_reference(r["text"])} for r in
                               db.execute("SELECT text FROM reference_entries WHERE paper_id = ? ORDER BY position", (paper_id,))]
    paper["apa"], paper["bibtex"] = citations.apa(paper), citations.bibtex(paper)
    return paper


class PaperChange(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=300)
    authors: list[str] | None = None
    year: int | None = Field(None, ge=1800, le=2100)
    venue: str | None = Field(None, max_length=300)
    pages_cited: str | None = Field(None, max_length=30)
    doi: str | None = Field(None, max_length=120)
    tags: list[str] | None = None
    project_id: int | None = None


@app.patch("/api/papers/{paper_id}")
def change_paper(paper_id: int, change: PaperChange, user=Depends(current_user)):
    values = change.model_dump(exclude_unset=True)
    with connect() as db:
        own_paper(db, user, paper_id)
        if values.get("project_id") is not None:
            own_project(db, user, values["project_id"])
        for name, value in values.items():            # the names come from PaperChange, never from the request itself
            if name in ("authors", "tags"):
                value = json.dumps(list(dict.fromkeys(v.strip()[:80] for v in value if v.strip()))[:40])
            db.execute(f"UPDATE papers SET {name} = ? WHERE id = ?", (value, paper_id))
        return own_paper(db, user, paper_id)


@app.delete("/api/papers/{paper_id}")
def delete_paper(paper_id: int, user=Depends(current_user)):
    """Remove the paper, everything worked out from it, and the PDF file itself."""
    with connect() as db:
        own_paper(db, user, paper_id)
        row = db.execute("SELECT user_id, file_hash FROM papers WHERE id = ?", (paper_id,)).fetchone()
        db.execute("DELETE FROM papers WHERE id = ?", (paper_id,))
    worker.pdf_path(row).unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/papers/{paper_id}/read-again")
def read_again(paper_id: int, user=Depends(current_user)):
    with connect() as db:
        own_paper(db, user, paper_id)
    worker.add(paper_id)
    return {"ok": True}


@app.get("/api/papers/{paper_id}/pages/{number}.png")
def page_picture(paper_id: int, number: int, user=Depends(current_user)):
    with connect() as db:
        paper = own_paper(db, user, paper_id)
        row = db.execute("SELECT user_id, file_hash FROM papers WHERE id = ?", (paper_id,)).fetchone()
    if not 1 <= number <= (paper["pages"] or 0):
        raise HTTPException(404, "This paper has no such page.")
    return Response(page_image(worker.pdf_path(row), number), media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/sentences/{sentence_id}")
def show_sentence(sentence_id: int, user=Depends(current_user)):
    """Where a sentence was printed: its page and the boxes to highlight."""
    with connect() as db:
        row = db.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        if not row:
            raise HTTPException(404, "This passage is no longer in your library.")
        paper = own_paper(db, user, row["paper_id"])
    return {"sentence_id": sentence_id, "paper_id": paper["id"], "title": paper["title"], "name": paper["name"], "pages": paper["pages"],
            "page": row["page"], "section": row["section"], "text": row["text"], "boxes": json.loads(row["boxes"])}


class FieldChange(BaseModel):
    value: str | None = Field(None, max_length=3000)
    status: str | None = Field(None, pattern="^(unverified|verified|rejected)$")


@app.patch("/api/papers/{paper_id}/fields/{name}")
def change_field(paper_id: int, name: str, change: FieldChange, user=Depends(current_user)):
    """The user checks a value: confirm it, correct it or reject it."""
    with connect() as db:
        own_paper(db, user, paper_id)
        if not db.execute("SELECT 1 FROM fields WHERE paper_id = ? AND name = ?", (paper_id, name)).fetchone():
            raise HTTPException(404, "This paper has no such field.")
        if change.value is not None:
            db.execute("UPDATE fields SET value = ?, status = 'edited', updated = CURRENT_TIMESTAMP WHERE paper_id = ? AND name = ?",
                       (change.value.strip(), paper_id, name))
        elif change.status:
            db.execute("UPDATE fields SET status = ?, updated = CURRENT_TIMESTAMP WHERE paper_id = ? AND name = ?", (change.status, paper_id, name))
        return compare.field_with_sources(db, db.execute("SELECT * FROM fields WHERE paper_id = ? AND name = ?", (paper_id, name)).fetchone())


# ---------------------------------------------------------------- projects

class Name(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def own_project(db, user, project_id):
    if not db.execute("SELECT 1 FROM projects WHERE id = ? AND user_id = ?", (project_id, user["id"])).fetchone():
        raise HTTPException(404, "You have no such project.")


@app.post("/api/projects")
def add_project(data: Name, user=Depends(current_user)):
    with connect() as db:
        return {"id": db.execute("INSERT INTO projects (user_id, name) VALUES (?,?)", (user["id"], data.name.strip())).lastrowid, "name": data.name.strip()}


@app.patch("/api/projects/{project_id}")
def rename_project(project_id: int, data: Name, user=Depends(current_user)):
    with connect() as db:
        own_project(db, user, project_id)
        db.execute("UPDATE projects SET name = ? WHERE id = ?", (data.name.strip(), project_id))
    return {"ok": True}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: int, user=Depends(current_user)):
    """Removes only the group. The papers stay in the library."""
    with connect() as db:
        own_project(db, user, project_id)
        db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    return {"ok": True}


# ---------------------------------------------------------------- search and questions

def paper_numbers(text):
    return [int(x) for x in (text or "").split(",") if x.strip().isdigit()][:200]


@app.get("/api/search")
def find_passages(q: str, mode: str = "best", papers: str = "", user=Depends(current_user)):
    if mode not in ("best", "keyword", "meaning"):
        raise HTTPException(400, "Unknown way of searching.")
    with connect() as db:
        found = search(db, user["id"], q[:500], mode, 8, paper_numbers(papers)) if q.strip() else []
        for p in found:
            p.pop("vector")
            first = db.execute("SELECT id FROM sentences WHERE paper_id = ? AND position = ?", (p["paper_id"], p["first"])).fetchone()
            p["sentence_id"] = first["id"] if first else None
            p["name"] = own_paper(db, user, p["paper_id"])["name"]
    return {"passages": found}


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    papers: list[int] = []


@app.post("/api/ask")
def ask(data: Question, user=Depends(current_user)):
    with connect() as db:
        result = answers.answer(db, user["id"], data.question.strip(), data.papers)
        names = {p["paper_id"]: own_paper(db, user, p["paper_id"])["name"] for p in result["passages"]}
    for passage in result["passages"]:
        passage["name"] = names[passage["paper_id"]]
    return result


# ---------------------------------------------------------------- comparison, gaps and citations

class Selection(BaseModel):
    papers: list[int] = Field(min_length=compare.LEAST, max_length=compare.MOST)
    name: str = Field("", max_length=120)


@app.post("/api/compare")
def compare_papers(data: Selection, user=Depends(current_user)):
    with connect() as db:
        return compare.table(db, user["id"], data.papers)


@app.post("/api/compare/describe")
def describe(data: Selection, user=Depends(current_user)):
    """Written similarities and differences. Only available with a language model key."""
    if not llm.available():
        raise HTTPException(400, "Written comparisons need a language model key. See the README.")
    with connect() as db:
        table = compare.table(db, user["id"], data.papers)
    try:
        return llm.describe_comparison([{"name": p["name"], "fields": {k: c["value"] for k, c in p["cells"].items()}} for p in table["papers"]])
    except llm.LLMProblem as problem:
        raise HTTPException(502, str(problem))


@app.get("/api/compare.csv")
def compare_csv(papers: str, user=Depends(current_user)):
    with connect() as db:
        table = compare.table(db, user["id"], paper_numbers(papers)[:compare.MOST])
    return Response(compare.as_csv(table), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="comparison.csv"'})


@app.get("/api/comparisons")
def list_comparisons(user=Depends(current_user)):
    with connect() as db:
        return [{"id": r["id"], "name": r["name"], "papers": json.loads(r["paper_ids"]), "created": r["created"]}
                for r in db.execute("SELECT * FROM comparisons WHERE user_id = ? ORDER BY id DESC", (user["id"],))]


@app.post("/api/comparisons")
def save_comparison(data: Selection, user=Depends(current_user)):
    with connect() as db:
        names = [own_paper(db, user, i)["name"] for i in data.papers]
        name = data.name.strip() or f"{names[0]} and {len(names) - 1} more"
        return {"id": db.execute("INSERT INTO comparisons (user_id, name, paper_ids) VALUES (?,?,?)", (user["id"], name, json.dumps(data.papers))).lastrowid, "name": name}


@app.delete("/api/comparisons/{comparison_id}")
def delete_comparison(comparison_id: int, user=Depends(current_user)):
    with connect() as db:
        db.execute("DELETE FROM comparisons WHERE id = ? AND user_id = ?", (comparison_id, user["id"]))
    return {"ok": True}


@app.post("/api/gaps/find")
def find_gaps(data: Selection, user=Depends(current_user)):
    with connect() as db:
        return compare.candidate_gaps(db, user["id"], data.papers)


class Gap(BaseModel):
    text: str = Field(min_length=3, max_length=1000)
    papers: list[int] = []
    evidence: list[int] = []


@app.get("/api/gaps")
def list_gaps(user=Depends(current_user)):
    with connect() as db:
        gaps = []
        for row in db.execute("SELECT * FROM gaps WHERE user_id = ? ORDER BY id DESC", (user["id"],)):
            sources = [dict(r) for i in json.loads(row["evidence"]) for r in db.execute(
                "SELECT sentences.id AS sentence_id, page, text FROM sentences JOIN papers ON papers.id = paper_id WHERE sentences.id = ? AND user_id = ?", (i, user["id"]))]
            gaps.append({"id": row["id"], "text": row["text"], "sources": sources})
        return gaps


@app.post("/api/gaps")
def keep_gap(data: Gap, user=Depends(current_user)):
    with connect() as db:
        return {"id": db.execute("INSERT INTO gaps (user_id, paper_ids, text, evidence, status) VALUES (?,?,?,?, 'kept')",
                                 (user["id"], json.dumps(data.papers), data.text.strip(), json.dumps(data.evidence))).lastrowid}


@app.delete("/api/gaps/{gap_id}")
def delete_gap(gap_id: int, user=Depends(current_user)):
    with connect() as db:
        db.execute("DELETE FROM gaps WHERE id = ? AND user_id = ?", (gap_id, user["id"]))
    return {"ok": True}


@app.get("/api/citations")
def export_citations(style: str = "bibtex", papers: str = "", references_of: int | None = None, user=Depends(current_user)):
    """Citations for chosen papers, or for the reference list inside one paper."""
    write = citations.bibtex if style == "bibtex" else citations.apa
    with connect() as db:
        if references_of:
            own_paper(db, user, references_of)
            entries = [citations.read_reference(r["text"]) for r in
                       db.execute("SELECT text FROM reference_entries WHERE paper_id = ? ORDER BY position", (references_of,))]
        else:
            entries = [own_paper(db, user, i) for i in paper_numbers(papers)]
    text = "\n\n".join(write(e) for e in entries) + "\n"
    name = "references.bib" if style == "bibtex" else "references.txt"
    return PlainTextResponse(text, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- notes

class Note(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    paper_id: int | None = None
    sentence_id: int | None = None


def note_card(db, row):
    note = {"id": row["id"], "text": row["text"], "updated": row["updated"], "paper_id": row["paper_id"], "paper": None, "source": None}
    if row["paper_id"]:
        paper = db.execute("SELECT * FROM papers WHERE id = ?", (row["paper_id"],)).fetchone()
        note["paper"] = paper_card(paper)["name"] if paper else None
    if row["sentence_id"]:
        source = db.execute("SELECT id AS sentence_id, page, text FROM sentences WHERE id = ?", (row["sentence_id"],)).fetchone()
        note["source"] = dict(source) if source else None
    return note


def own_note(db, user, note_id):
    row = db.execute("SELECT * FROM notes WHERE id = ? AND user_id = ?", (note_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, "You have no such note.")
    return row


@app.get("/api/notes")
def list_notes(paper_id: int | None = None, user=Depends(current_user)):
    with connect() as db:
        rows = db.execute("SELECT * FROM notes WHERE user_id = ? AND (? IS NULL OR paper_id = ?) ORDER BY updated DESC, id DESC", (user["id"], paper_id, paper_id)).fetchall()
        return [note_card(db, r) for r in rows]


@app.post("/api/notes")
def add_note(data: Note, user=Depends(current_user)):
    with connect() as db:
        if data.sentence_id:                          # a note on a sentence also belongs to that sentence's paper
            row = db.execute("SELECT paper_id FROM sentences WHERE id = ?", (data.sentence_id,)).fetchone()
            data.paper_id = row["paper_id"] if row else None
        if data.paper_id:
            own_paper(db, user, data.paper_id)
        note_id = db.execute("INSERT INTO notes (user_id, paper_id, sentence_id, text, vector) VALUES (?,?,?,?,?)",
                             (user["id"], data.paper_id, data.sentence_id if data.paper_id else None, data.text.strip(), embed([data.text])[0].tobytes())).lastrowid
        return note_card(db, own_note(db, user, note_id))


@app.patch("/api/notes/{note_id}")
def change_note(note_id: int, data: Note, user=Depends(current_user)):
    with connect() as db:
        own_note(db, user, note_id)
        db.execute("UPDATE notes SET text = ?, vector = ?, updated = CURRENT_TIMESTAMP WHERE id = ?", (data.text.strip(), embed([data.text])[0].tobytes(), note_id))
        return note_card(db, own_note(db, user, note_id))


@app.delete("/api/notes/{note_id}")
def delete_note(note_id: int, user=Depends(current_user)):
    with connect() as db:
        own_note(db, user, note_id)
        db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    return {"ok": True}


@app.get("/api/notes/{note_id}/related")
def related_notes(note_id: int, user=Depends(current_user)):
    """Other notes about a similar topic, found by meaning."""
    import numpy as np
    with connect() as db:
        this = np.frombuffer(own_note(db, user, note_id)["vector"], dtype=np.float32)
        rows = db.execute("SELECT * FROM notes WHERE user_id = ? AND id != ?", (user["id"], note_id)).fetchall()
        scored = sorted(((float(np.frombuffer(r["vector"], dtype=np.float32) @ this), r) for r in rows), key=lambda x: -x[0])
        return [note_card(db, r) for score, r in scored[:3] if score > 0.55]


# ---------------------------------------------------------------- the page itself

app.mount("/static", StaticFiles(directory=config.STATIC), name="static")


@app.get("/{path:path}")
def page(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Unknown address.")
    return FileResponse(config.STATIC / "index.html")
