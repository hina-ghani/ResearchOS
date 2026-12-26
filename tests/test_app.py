"""The app as a user meets it: upload, ask, check, compare, find gaps, cite and take notes."""
import csv
import hashlib
import io
import subprocess
import sys

from conftest import LIAR, STYLE, Browser

from app import accounts, config, worker


def test_papers_are_read(library):
    papers = library.get("/api/papers").json()["papers"]
    assert {p["status"] for p in papers} == {"ready"} and all(p["found"] >= 7 for p in papers)


def test_upload_refuses_what_it_cannot_use(library):
    assert library.post("/api/papers", files={"file": ("notes.pdf", b"just text", "application/pdf")}).status_code == 415
    assert library.post("/api/papers", files={"file": ("big.pdf", b"%PDF-" + b"0" * (20 * 1024 * 1024), "application/pdf")}).status_code == 413
    again = library.upload(LIAR)
    assert again.status_code == 409 and "already in your library" in again.json()["detail"]


def test_a_damaged_pdf_fails_with_a_reason_and_can_be_deleted(library):
    paper_id = library.post("/api/papers", files={"file": ("bad.pdf", b"%PDF-1.4 nonsense", "application/pdf")}).json()["id"]
    worker.jobs.join()
    paper = library.get(f"/api/papers/{paper_id}").json()
    assert paper["status"] == "failed" and "could not be opened" in paper["problem"]
    assert library.delete(f"/api/papers/{paper_id}").status_code == 200
    assert library.get(f"/api/papers/{paper_id}").status_code == 404


def test_a_paper_can_be_deleted_while_it_is_being_read(library, caplog):
    paper_id = library.upload(config.SAMPLES / "live-demo" / "X-Fact.pdf").json()["id"]
    assert library.delete(f"/api/papers/{paper_id}").json() == {"ok": True}
    worker.jobs.join()
    assert not caplog.records and library.get(f"/api/papers/{paper_id}").status_code == 404
    assert sorted(p.name for p in config.DATA.glob("papers/*/*.pdf")) == sorted(f"{hashlib.sha256(p.read_bytes()).hexdigest()}.pdf" for p in (LIAR, STYLE))


def test_scripts_are_sent_as_javascript_even_if_the_computer_disagrees():
    code = "import mimetypes; mimetypes.add_type('text/plain', '.js'); import app.main; print(mimetypes.guess_type('app.js')[0])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=config.ROOT).stdout.strip() == "text/javascript"


def test_answer_quotes_the_right_sentence_and_page(library):
    answer = library.post("/api/ask", json={"question": "Does style-based fake news detection work?"}).json()
    assert answer["found"] and "style-based fake news detection does not work" in answer["quotes"][0]["text"]
    place = library.get(f"/api/sentences/{answer['quotes'][0]['sentence_id']}").json()
    assert place["page"] == 1 and place["boxes"]
    picture = library.get(f"/api/papers/{place['paper_id']}/pages/{place['page']}.png")
    assert picture.headers["content-type"] == "image/png" and picture.content[:4] == b"\x89PNG"


def test_it_does_not_guess(library):
    off_topic = library.post("/api/ask", json={"question": "Who won the football match yesterday evening?"}).json()
    assert not off_topic["found"] and off_topic["quotes"] == []
    not_named = library.post("/api/ask", json={"question": "How accurate is fake news detection in Urdu?"}).json()
    assert not not_named["found"] and not_named["missing"] == ["Urdu"]


def test_three_ways_to_search(library):
    for mode in ("best", "keyword", "meaning"):
        passages = library.get("/api/search", params={"q": "random forest", "mode": mode}).json()["passages"]
        assert any("random forest" in p["text"] for p in passages), mode
    assert library.get("/api/search", params={"q": '" OR * NEAR(', "mode": "keyword"}).status_code == 200


def test_every_found_value_has_a_source(library):
    for paper_id in library.ids.values():
        for field in library.get(f"/api/papers/{paper_id}").json()["fields"]:
            assert bool(field["value"]) == bool(field["sources"]), field["name"]


def test_checked_values_survive_reading_again(library):
    paper_id = library.ids["P17-2067.pdf"]
    library.patch(f"/api/papers/{paper_id}/fields/Limitations", json={"value": "Only short political statements in English."})
    library.patch(f"/api/papers/{paper_id}/fields/Datasets", json={"status": "verified"})
    library.post(f"/api/papers/{paper_id}/read-again")
    worker.jobs.join()
    fields = {f["name"]: f for f in library.get(f"/api/papers/{paper_id}").json()["fields"]}
    assert fields["Limitations"]["value"].startswith("Only short") and fields["Limitations"]["status"] == "edited"
    assert "LIAR" in fields["Datasets"]["value"] and fields["Datasets"]["status"] == "verified"


def test_comparison_and_its_file(library):
    ids = list(library.ids.values())
    table = library.post("/api/compare", json={"papers": ids}).json()
    assert [p["name"] for p in table["papers"]] == ["Wang 2017", "Potthast et al. 2018"]
    assert any("cannot be ranked" in o["text"] for o in table["observations"])
    rows = list(csv.reader(io.StringIO(library.get(f"/api/compare.csv?papers={ids[0]},{ids[1]}").text.lstrip("\ufeff"))))
    assert rows[0] == ["Field", "Wang 2017", "Potthast et al. 2018"] and len(rows) == 10 and "[p. " in rows[1][1]
    assert library.post("/api/compare", json={"papers": ids[:1]}).status_code == 422


def test_gaps_point_to_the_authors_own_words(library):
    found = library.post("/api/gaps/find", json={"papers": list(library.ids.values())}).json()
    language = next(g for g in found["gaps"] if g["theme"] == "Other languages")
    assert language["papers"] == ["Potthast et al. 2018"] and "only English news articles" in language["evidence"][0]["text"]


def test_citations(library):
    paper_id = library.ids["P18-1022.pdf"]
    library.patch(f"/api/papers/{paper_id}", json={"venue": "Proceedings of ACL", "pages_cited": "231–240"})
    paper = library.get(f"/api/papers/{paper_id}").json()
    assert paper["apa"].startswith("Potthast, M., Kiesel, J.,") and "(2018)" in paper["apa"] and "(pp. 231–240)" in paper["apa"]
    assert "@inproceedings{potthast2018stylometric," in library.get(f"/api/citations?style=bibtex&papers={paper_id}").text


def test_notes_keep_their_passage(library):
    quote = library.post("/api/ask", json={"question": "Which toolkit was used for logistic regression?"}).json()["quotes"][0]
    note = library.post("/api/notes", json={"text": "Uses LIBSHORTTEXT for the simple models", "sentence_id": quote["sentence_id"]}).json()
    assert note["paper"] == "Wang 2017" and note["source"]["page"] == quote["page"]
    other = library.post("/api/notes", json={"text": "The simple models were trained with a toolkit for short texts"}).json()
    assert [n["id"] for n in library.get(f"/api/notes/{note['id']}/related").json()] == [other["id"]]
    assert library.delete(f"/api/notes/{note['id']}").status_code == 200


def test_nobody_can_open_another_persons_work(library):
    paper_id = library.ids["P17-2067.pdf"]
    sentence_id = library.get(f"/api/papers/{paper_id}").json()["fields"][0]["sources"][0]["sentence_id"]
    with Browser() as stranger:
        assert stranger.get("/api/papers").status_code == 401
        stranger.post("/api/sign-up", json={"name": "Bilal", "email": "bilal@example.com", "password": "another password"})
        assert stranger.get("/api/papers").json()["papers"] == []
        for address in (f"/api/papers/{paper_id}", f"/api/papers/{paper_id}/pages/1.png", f"/api/sentences/{sentence_id}", f"/api/citations?papers={paper_id}"):
            assert stranger.get(address).status_code == 404, address
        assert stranger.delete(f"/api/papers/{paper_id}").status_code == 404
        assert stranger.post("/api/notes", json={"text": "hello", "sentence_id": sentence_id}).status_code == 404
        assert stranger.get("/api/search", params={"q": "fake news"}).json()["passages"] == []
        assert stranger.post("/api/compare", json={"papers": [paper_id, paper_id + 1]}).json()["papers"] == []


def test_accounts(library, capsys):
    with Browser() as browser:
        assert browser.post("/api/sign-in", json={"email": "aisha@example.com", "password": "wrong password"}).status_code == 400
        assert browser.post("/api/sign-in", json={"email": "aisha@example.com", "password": "correct horse"}).status_code == 200
        assert browser.get("/api/me").json()["name"] == "Aisha"
        browser.post("/api/sign-out")
        assert browser.get("/api/me").status_code == 401
        browser.post("/api/sign-up", json={"name": "Chand", "email": "chand@example.com", "password": "first password"})
        browser.post("/api/forgot-password", json={"email": "chand@example.com"})
        code = capsys.readouterr().out.split("chand@example.com: ")[1][:8]
        assert browser.post("/api/reset-password", json={"email": "chand@example.com", "code": "00000000", "password": "second password"}).status_code == 400
        assert browser.post("/api/reset-password", json={"email": "chand@example.com", "code": code, "password": "second password"}).status_code == 200
        assert browser.post("/api/sign-in", json={"email": "chand@example.com", "password": "first password"}).status_code == 400


def test_password_guessing_is_slowed_down(library):
    with Browser() as browser:
        replies = [browser.post("/api/sign-in", json={"email": "aisha@example.com", "password": f"guess number {i}"}).json()["detail"] for i in range(10)]
    assert "Too many tries" in replies[-1]
    accounts._attempts.clear()


def test_changes_from_another_website_are_refused(library):
    assert library.post("/api/sign-out", headers={"X-Workspace": ""}).status_code == 403
    assert library.get("/api/me").status_code == 200
