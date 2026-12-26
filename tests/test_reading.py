"""Reading PDFs: sections, sentences, words cut at line ends, positions and references."""
import pytest
from conftest import LIAR, STYLE

from app.citations import read_reference
from app.pdf_reader import UnreadablePDF, _split_sentences, read_pdf


@pytest.fixture(scope="module")
def liar():
    return read_pdf(LIAR)


def test_title_author_and_year(liar):
    assert "Liar, Liar Pants on Fire" in liar.title
    assert liar.authors == ["William Yang Wang"]
    assert liar.year == 2017


def test_sections_are_followed_in_order(liar):
    sections = list(dict.fromkeys(s.section for s in liar.sentences))
    assert sections[0] == "Abstract" and sections[1] == "1 Introduction" and sections[-1] == "5 Conclusion"


def test_words_cut_at_a_line_end_are_joined(liar):
    text = " ".join(s.text for s in liar.sentences)
    assert "challenging problem in deception detection" in text       # printed as "chal-lenging"
    assert "broad-coverage" in text and "broadcoverage" not in text    # a real hyphen is kept


def test_reference_list_is_not_part_of_the_text(liar):
    assert not any("Journal of Machine Learning Research" in s.text for s in liar.sentences)
    assert len(liar.references) == 16


def test_every_sentence_knows_its_place(liar):
    for s in liar.sentences:
        assert 1 <= s.page <= liar.pages and s.boxes
        for page, left, top, right, bottom in s.boxes:
            assert 0 <= left < right <= 1.01 and 0 <= top < bottom <= 1.01


def test_abbreviations_do_not_end_a_sentence():
    text = "Smith et al. (2020) used it. We, e.g. in Fig. 2, did not! Why?"
    pieces = ["".join(c for c, _, _ in p).strip() for p in _split_sentences([(c, 1, i) for i, c in enumerate(text)])]
    assert pieces == ["Smith et al. (2020) used it.", "We, e.g. in Fig. 2, did not!", "Why?"]


def test_a_file_that_is_not_a_pdf_gives_a_clear_message(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 this is not really a PDF")
    with pytest.raises(UnreadablePDF, match="could not be opened"):
        read_pdf(broken)


def test_references_without_indent_are_split_by_spacing():
    references = read_pdf(STYLE).references
    assert len(references) == 34 and references[0].startswith("Daron Acemoglu")


def test_reading_one_reference():
    found = read_reference("Yoon Kim. 2014. Convolutional neural networks for sentence classification. In Proceedings of EMNLP.")
    assert found["authors"] == ["Yoon Kim"] and found["year"] == 2014
    assert found["title"] == "Convolutional neural networks for sentence classification" and found["venue"] == "Proceedings of EMNLP"
