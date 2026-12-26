"""Turn a PDF into clean sentences that remember where they came from.

This is step 1 of the pipeline. The output is a list of sentences, and every
sentence knows its section, its page and its exact position on that page.
Everything the app shows later (answers, summaries, table cells) points back to
one of these sentences, which is how it can highlight its source.
"""
import io
import json
import re
import threading
import unicodedata
from ctypes import byref, c_int, create_string_buffer
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from .config import MODELS

MAX_PAGES = 120
PDFIUM = threading.Lock()          # the PDF library can only do one thing at a time

# Headings that papers use without a number in front of them.
KNOWN_HEADINGS = re.compile(
    r"^(abstract|introduction|background|related works?|literature review|methods?|methodology|"
    r"materials and methods|experiments?|results|results and discussion|discussion|limitations?|"
    r"conclusions?|conclusions? and future works?|future works?|acknowledge?ments?|ethical considerations|"
    r"ethics statement|references|bibliography|appendix|appendices)$", re.I)
NUMBERED_HEADING = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2})*\.?|[IVX]{1,5}\.)\s+([A-Z][^\n]{2,90})$")
APPENDIX_HEADING = re.compile(r"^[A-Z](?:\.\d{1,2})*\.?\s+([A-Z][^\n]{2,90})$")      # only after the reference list
CHECKLIST = re.compile(r"(responsible nlp|paper|reproducibility) checklist", re.I)
CAPTION = re.compile(r"^(figure|fig\.|table|algorithm)\s*\d+\s*[:.]", re.I)
PAGE_FURNITURE = re.compile(
    r"^(\d{1,5}|proceedings of .*|.*association for computational linguistics.*|https?://doi\.org/\S+|"
    r".*creativecommons\.org.*|©.*|c [12]\d{3} .*|arxiv:.*)$", re.I)
LINE_END_HYPHENS = "\x02\ufffe\u00ad"
LOOSE_ACCENTS = "\u00b4\u00a8\u02c6\u02dc\u0060\u00b8"      # LaTeX prints some accents as separate characters
PREFIXES = {"mis", "non", "pre", "sub", "dis", "anti", "multi", "inter", "intra", "over", "under", "semi", "auto",
            "micro", "macro", "hyper", "super", "trans", "meta", "para", "pseudo", "out", "fore", "counter", "bio"}


class UnreadablePDF(Exception):
    """Raised with a message that can be shown to the user as it is."""


@dataclass
class Line:
    page: int
    text: str
    chars: list          # one (character, position in the page) pair per character of text
    size: float
    bold: bool
    x: float
    y: float             # 0 is the top of the page, 1 is the bottom
    hyphen: bool         # the line ends in the middle of a word


@dataclass
class Sentence:
    text: str
    page: int
    section: str
    boxes: list          # [page, left, top, right, bottom], as fractions of the page


@dataclass
class Paper:
    title: str = ""
    authors: list = field(default_factory=list)
    year: int | None = None
    pages: int = 0
    sentences: list = field(default_factory=list)
    references: list = field(default_factory=list)


def page_image(path, number, scale=1.7):
    """A picture of one page, as PNG bytes."""
    with PDFIUM:
        document = pdfium.PdfDocument(path.read_bytes())
        try:
            picture = document[number - 1].render(scale=scale).to_pil()
        finally:
            document.close()
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def read_pdf(path):
    """Read one PDF file and return a Paper."""
    with PDFIUM:
        return _read(path)


def _read(path):
    try:
        document = pdfium.PdfDocument(path.read_bytes())       # from memory, because Windows cannot delete a file that is open
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise UnreadablePDF("This PDF is locked with a password. Save an unlocked copy and upload that.")
        raise UnreadablePDF("This file could not be opened as a PDF. It may be damaged.")
    try:
        if len(document) > MAX_PAGES:
            raise UnreadablePDF(f"This PDF has {len(document)} pages. The limit is {MAX_PAGES}.")
        pages = [document[i] for i in range(len(document))]
        text_pages = [page.get_textpage() for page in pages]
        lines = [line for n, (page, text) in enumerate(zip(pages, text_pages), 1) for line in _lines(n, page, text)]
        if sum(len(line.text) for line in lines) < 400:
            raise UnreadablePDF("No selectable text was found. Scanned papers are not supported yet.")
        info = document.get_metadata_dict()
        body = _body_size(lines)
        paper = Paper(pages=len(pages))
        paper.title, paper.authors = _title_and_authors(lines, body, info, text_pages[0])
        paper.year = _year(lines, info)
        lines = _without_tables(_without_furniture(lines))
        paper.sentences, reference_lines = _sentences(lines, body, pages, text_pages)
        paper.references = _references(reference_lines)
        if not paper.sentences:
            raise UnreadablePDF("The text of this PDF could not be separated into sentences.")
        return paper
    finally:
        document.close()


# ---------------------------------------------------------------- lines and fonts

def _lines(number, page, text_page):
    """Split one page into lines and note each line's font size, weight and place."""
    width, height = page.get_size()
    total = text_page.count_chars()
    lines, current = [], []

    def finish(hyphen=False):
        visible = [c for c in current if not c[0].isspace()]
        if visible:
            sizes = Counter(round(c[2], 1) for c in visible)
            size = max(sizes, key=lambda s: (sizes[s], s))
            # Small raised characters are footnote marks, not words.
            kept = [c for c in current if c[0].isspace() or c[2] >= size * 0.78 or not c[0].isdigit()]
            if len(kept) > 1 and kept[-1][0] == "-" and kept[-2][0].isalpha():
                hyphen = True
                kept.pop()
            chars = [(out, c[1]) for c in kept if c[0] not in LOOSE_ACCENTS
                     for out in unicodedata.normalize("NFKC", c[0])]
            text = "".join(c[0] for c in chars)
            if text.strip():
                left, bottom, right, top = text_page.get_charbox(visible[0][1])
                lines.append(Line(number, text, chars, size, _is_bold(text_page, visible[0][1]),
                                  left / width, 1 - top / height, hyphen))
        current.clear()

    for i in range(total):
        code = raw.FPDFText_GetUnicode(text_page, i)
        character = chr(code) if 0 < code < 0x110000 and not 0xD800 <= code < 0xE000 else " "
        if character in "\r\n":
            finish()
        elif character in LINE_END_HYPHENS:           # PDFium puts this where a word was cut at a line end
            finish(hyphen=True)
        else:
            current.append((character, i, _font_size(text_page, i)))
    finish()
    return lines


def _font_size(text_page, i):
    matrix = raw.FS_MATRIX()
    scale = 1.0
    if raw.FPDFText_GetMatrix(text_page, i, byref(matrix)):
        scale = (matrix.c ** 2 + matrix.d ** 2) ** 0.5 or 1.0
    return raw.FPDFText_GetFontSize(text_page, i) * scale


def _is_bold(text_page, i):
    flags = c_int()
    length = raw.FPDFText_GetFontInfo(text_page, i, None, 0, byref(flags))
    name = create_string_buffer(max(length, 1))
    raw.FPDFText_GetFontInfo(text_page, i, name, length, byref(flags))
    return bool(re.search(r"bold|medi|black|heavy|cmbx|sfbx|-bd", name.value.decode("utf-8", "replace"), re.I))


def _body_size(lines):
    """The font size that most of the paper is written in."""
    sizes = Counter()
    for line in lines:
        sizes[round(line.size * 2) / 2] += len(line.text)
    return sizes.most_common(1)[0][0]


def _without_furniture(lines):
    """Drop page numbers, running headers and copyright lines."""
    places = Counter()
    for line in lines:
        if line.y < 0.09 or line.y > 0.91:
            places[re.sub(r"\d+", "#", line.text.strip())] += 1
    kept = []
    for line in lines:
        text = line.text.strip()
        on_edge = line.y < 0.09 or line.y > 0.9
        if on_edge and (PAGE_FURNITURE.match(text) or places[re.sub(r"\d+", "#", text)] >= 3):
            continue
        if re.match(r"arxiv:\d{4}\.\d+", text, re.I):
            continue
        kept.append(line)
    return kept


def _without_tables(lines):
    """Drop the cells of a table. They sit just before or just after its "Table 3:" caption."""
    def is_cell(line):
        words = line.text.split()
        numbers = sum(any(c.isdigit() for c in w) for w in words)
        return len(words) <= 6 or numbers >= len(words) * 0.3

    drop = set()
    for n, line in enumerate(lines):
        if not re.match(r"^\s*table\s*\d+\s*[:.]", line.text, re.I):
            continue
        cells = []
        for i in range(n - 1, max(n - 60, -1), -1):
            if lines[i].page != line.page or not is_cell(lines[i]) or lines[i].bold and lines[i].size > line.size * 1.05:
                break
            cells.append(i)
        if len(cells) >= 4:                           # fewer than this is just the end of a paragraph
            drop.update(cells)
    return [line for n, line in enumerate(lines) if n not in drop]


# ---------------------------------------------------------------- sections and sentences

def _heading(line, body, after_references=False):
    """Return the heading text if this line is a section heading, otherwise None."""
    text = re.sub(r"\s+", " ", line.text).strip()
    if len(text) > 95:
        return None
    if KNOWN_HEADINGS.match(text.rstrip(".:")) and text[0].isupper() and (line.bold or line.size >= body or text.isupper()):
        return text.rstrip(".:").capitalize() if text.isupper() else text.rstrip(".:")
    if CHECKLIST.search(text) and line.bold:
        return "Checklist"
    capitals = re.match(r"^(\d{1,2}(?:\.\d{1,2})*\.?|[IVX]{1,5}\.) ([A-Z][A-Z :,&/-]{4,60})$", text)       # "II. RELATED WORK"
    if capitals:
        return f"{capitals.group(1)} {capitals.group(2).capitalize()}"
    match = NUMBERED_HEADING.match(text) or (after_references and APPENDIX_HEADING.match(text))
    if match and line.size >= body * 0.97 and (line.bold or line.size >= body * 1.1):
        words = match.group(1).split()
        if sum(w[:1].isdigit() for w in words) <= len(words) / 3 and not text.endswith((",", ";")):
            return text
    return None


def _is_prose(line, body):
    text = line.text.strip()
    if line.size < body * 0.88 or line.size > body * 1.2:
        return False
    letters = sum(c.isalpha() or c.isspace() for c in text)
    return letters / len(text) > 0.6 or bool(re.search(r"[a-z]{3}.*\b(19|20)\d\d\b", text))


def _sentences(lines, body, pages, text_pages):
    """Walk through the lines, follow the sections, and cut the text into sentences."""
    words_seen = _whole_words(lines)
    sentences, references = [], []
    section, buffer, started, caption, in_references = "Front matter", [], False, None, False

    def flush(name):
        for characters in _split_sentences(buffer):
            sentence = _make_sentence(characters, name, pages, text_pages)
            if sentence:
                sentences.append(sentence)
        buffer.clear()

    seen_references = seen_abstract = False
    has_abstract = any(re.match(r"^\s*abstract\b", line.text, re.I) for line in lines if line.page <= 2)
    skip_next = False
    for number, line in enumerate(lines):
        if skip_next:
            skip_next = False
            continue
        heading = _heading(line, body, seen_references)
        if heading == "Abstract" or (heading and heading.lower() == "abstract"):
            if seen_abstract:
                heading = None                        # an example abstract shown inside a figure
            seen_abstract = True
        run_in = not seen_abstract and re.match(r"^\s*abstract\s*[-—–:.]\s*", line.text, re.I)   # "Abstract—We present ..."
        if heading or run_in:
            flush(section)
            caption = None
            section = heading or "Abstract"
            if section == "Checklist":
                break                                 # the publisher's form at the end is not part of the research
            seen_abstract = seen_abstract or bool(run_in)
            started = True
            in_references = bool(re.match(r"^(\d+\.?\s+)?(references|bibliography)$", section, re.I))
            seen_references = seen_references or in_references
            if heading:
                # A long heading can run on to a second bold line.
                following = lines[number + 1] if number + 1 < len(lines) else None
                if (following and following.bold and abs(following.size - line.size) < 0.2 and not _heading(following, body, seen_references)
                        and following.size >= body * 1.05 and len(following.text.split()) <= 6
                        and following.page == line.page and re.match(r"^[A-Z\d]", section) and not KNOWN_HEADINGS.match(section)):
                    section += " " + following.text.strip()
                    skip_next = True
                continue
            line = Line(line.page, line.text[run_in.end():], line.chars[run_in.end():], body, False, line.x, line.y, line.hyphen)
        if in_references:
            references.append(line)
            continue
        if not started and has_abstract:
            continue                                  # title, authors and addresses
        if CAPTION.match(line.text.strip()):
            caption = line
            continue
        if caption is not None:
            near = line.page == caption.page and 0 < line.y - caption.y < 0.03 and abs(line.size - caption.size) < 0.25
            if near:
                caption = line
                continue
            caption = None
        if _is_prose(line, body):
            buffer.extend((c, line.page, i) for c, i in line.chars)
            if line.hyphen:
                _join_hyphen(buffer, lines, number, words_seen)
            else:
                buffer.append((" ", None, None))
    flush(section)
    return sentences, references


def _whole_words(lines):
    """Every word printed in one piece. Halves of words that were cut at a line end are left out."""
    seen = set()
    for number, line in enumerate(lines):
        words = re.findall(r"[a-z]+(?:-[a-z]+)*", line.text.lower())
        if line.hyphen:
            words = words[:-1]
        if number and lines[number - 1].hyphen:
            words = words[1:]
        seen.update(words)
    return seen


def _join_hyphen(buffer, lines, number, words_seen):
    """A word was cut at the end of a line. Decide if its hyphen is real ("low-cost") or not ("detec-tion")."""
    before = re.search(r"([A-Za-z]+)$", "".join(c for c, _, _ in buffer[-40:]))
    after = re.match(r"\s*([A-Za-z]+)", lines[number + 1].text) if number + 1 < len(lines) else None
    if not before or not after:
        return
    left, right = before.group(1).lower(), after.group(1).lower()
    known = words_seen | common_words()
    if left + right in known or (left in PREFIXES and after.group(1).islower()):
        return
    if f"{left}-{right}" in words_seen or (len(left) > 2 and len(right) > 2 and left in known and right in known):
        buffer.append(("-", None, None))


@lru_cache
def common_words():
    """Ordinary English words, borrowed from the vocabulary of the language model."""
    vocabulary = json.loads((MODELS / "meaning-tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"]
    return frozenset(w for w in vocabulary if w.isalpha() and len(w) > 2)


ABBREVIATION = re.compile(
    r"(?:\b(?:et al|e\.g|i\.e|cf|vs|etc|resp|approx|fig|figs|eq|eqs|sec|tab|no|vol|pp|dr|mr|mrs|prof|st|inc|ltd|dept)|\b[A-Z])\.$", re.I)


def _split_sentences(buffer):
    """Cut a run of characters into sentences at . ! or ? followed by a new start."""
    text = "".join(c for c, _, _ in buffer)
    start = 0
    for match in re.finditer(r"[.!?][”\"')\]]*\s+(?=[A-Z0-9“\"'(\[•])", text):
        before = text[max(0, match.start() - 14):match.start() + 1]
        if text[match.start()] == "." and ABBREVIATION.search(before):
            continue
        yield buffer[start:match.end()]
        start = match.end()
    yield buffer[start:]


def _make_sentence(characters, section, pages, text_pages):
    text = re.sub(r"\s+", " ", "".join(c for c, _, _ in characters)).strip()
    text = re.sub(r"\s+([,.;:!?)])", r"\1", text)
    words = text.split()
    if len(words) < 4 or len(text) > 1200 or sum(c.isalpha() for c in text) < len(text) * 0.55:
        return None
    placed = [(page, i) for c, page, i in characters if page is not None and not c.isspace()]
    if not placed:
        return None
    return Sentence(text, placed[0][0], section, _boxes(placed, pages, text_pages))


def _boxes(placed, pages, text_pages):
    """Rectangles that cover these characters, one per line of print."""
    boxes, run = [], [placed[0]]

    def close():
        page_number, first, last = run[0][0], run[0][1], run[-1][1]
        text_page = text_pages[page_number - 1]
        width, height = pages[page_number - 1].get_size()
        for n in range(text_page.count_rects(first, last - first + 1)):
            left, bottom, right, top = text_page.get_rect(n)
            if right - left > 0.5:
                boxes.append([page_number, left / width, 1 - top / height, right / width, 1 - bottom / height])

    for item in placed[1:]:
        if item[0] == run[-1][0] and 0 <= item[1] - run[-1][1] <= 4:
            run.append(item)
        else:
            close()
            run = [item]
    close()
    return _merge_boxes(boxes)


def _merge_boxes(boxes):
    """Join pieces that sit on the same line of print."""
    merged = []
    for box in boxes:
        last = merged[-1] if merged else None
        if last and last[0] == box[0] and abs((last[2] + last[4]) - (box[2] + box[4])) / 2 < 0.007 and -0.02 < box[1] - last[3] < 0.04:
            last[1], last[2] = min(last[1], box[1]), min(last[2], box[2])
            last[3], last[4] = max(last[3], box[3]), max(last[4], box[4])
        else:
            merged.append(list(box))
    return [[b[0]] + [round(v, 4) for v in b[1:]] for b in merged]


# ---------------------------------------------------------------- title, authors, year

def _title_and_authors(lines, body, info, text_page):
    first = [line for line in lines if line.page == 1 and line.y < 0.6 and not PAGE_FURNITURE.match(line.text.strip())]
    large = [line.size for line in first if line.size >= body * 1.15 and len(line.text.strip()) > 8]
    title, authors = "", []
    if large:
        biggest = max(large)
        title_lines = [line for line in first if line.size >= biggest * 0.93 and len(line.text.strip()) > 1]
        title = " ".join(re.sub(r"\s+", " ", line.text).strip() for line in title_lines)
        position = first.index(title_lines[-1])
        for line in first[position + 1:position + 14]:
            text = re.sub(r"\s+", " ", line.text).strip()
            if re.match(r"^abstract\b", text, re.I) or _heading(line, body):
                break
            if re.search(r"@|universit|institut|departm|school|college|laborator|research|google|microsoft|facebook|amazon|openai|nvidia|\binc\b|http|\d{4}|,\s*[A-Z]{2}\b|\.(edu|com|org)", text, re.I):
                continue
            for name in re.split(r",| and |;|&|•|·|\t", _with_gaps(line, text_page)):
                name = re.sub(r"[^\w.\-’' ]|\d|_", " ", name)
                name = re.sub(r"\s+", " ", name).strip()
                if 1 < len(name.split()) <= 4 and all(w[0].isupper() or w in ("de", "van", "der", "von", "bin", "al") for w in name.split()):
                    authors.append(name)
    known_title = (info.get("Title") or "").strip()
    if len(known_title.split()) >= 3 and not known_title.lower().startswith(("proceedings", "microsoft word", "untitled")):
        title = known_title
    listed = re.sub(r"\([^)]*\)", "", info.get("Author") or "")          # some files add email addresses in brackets
    known_authors = [a.strip() for a in re.split(r"\s*;\s*|\s+and\s+" + ("" if ";" in listed else r"|\s*,\s*"), listed) if len(a.split()) > 1]
    if any(re.search(r"association|university|ieee|acm|elsevier|springer", a, re.I) for a in known_authors):
        known_authors = []
    return title or "Untitled paper", known_authors or authors[:12]


def _with_gaps(line, text_page):
    """The line's text with a tab wherever there is a wide gap, as between two authors' names."""
    text, last_right = "", None
    for character, i in line.chars:
        if _font_size(text_page, i) < line.size * 0.8:
            continue                                  # small raised letters point to an affiliation
        if not character.isspace():
            left, _, right, _ = text_page.get_charbox(i, loose=True)
            if last_right is not None and left - last_right > line.size * 0.7:
                text += "\t"
            last_right = right
        text += character
    return text


def _year(lines, info):
    first = " ".join(line.text for line in lines if line.page == 1)
    for pattern in (r"arXiv:\d{4}\.\d+v?\d*\s*\[[^\]]+\]\s*\d+ \w+ (20\d\d)", r"(?:©|\bc)\s*(20\d\d|19\d\d)\b",
                    r"(?:Proceedings|Conference|Journal|Published|Vol)[^\n]{0,200}?\b(20\d\d|19\d\d)\b"):
        match = re.search(pattern, first)
        if match:
            return int(match.group(1))
    match = re.search(r"D:(\d{4})", info.get("CreationDate") or "")
    return int(match.group(1)) if match else None


# ---------------------------------------------------------------- reference list

def _references(lines):
    """Split the reference list into entries, using [1] numbers, the hanging indent or the space between entries."""
    if not lines:
        return []
    numbered = sum(bool(re.match(r"^\s*(\[\d+\]|\d{1,3}\.\s+[A-Z])", line.text)) for line in lines)
    entries = []
    columns = {}
    for line in lines:                                # left edge of each column on each page
        key = (line.page, line.x > 0.47)
        columns[key] = min(columns.get(key, 1), line.x)
    indented = [line.x - columns[(line.page, line.x > 0.47)] >= 0.008 for line in lines]
    steps = sorted(b.y - a.y for a, b in zip(lines, lines[1:]) if 0 < b.y - a.y < 0.05)
    usual_step = steps[len(steps) // 2] if steps else 0.02
    for number, line in enumerate(lines):
        text = re.sub(r"\s+", " ", line.text).strip()
        step = line.y - lines[number - 1].y if number else 0
        if numbered >= 3:
            starts = bool(re.match(r"^(\[\d+\]|\d{1,3}\.\s+[A-Z])", text))
        elif sum(indented) >= len(lines) * 0.25:
            starts = not indented[number]
        elif step > 0:
            starts = step > usual_step * 1.35
        else:                                         # first line of a new column
            starts = number > 0 and lines[number - 1].text.strip().endswith(".") and text[:1].isupper()
        if starts or not entries:
            entries.append([])
        entries[-1].append((text, line.hyphen))
    joined = []
    for entry in entries:
        text = ""
        for part, hyphen in entry:
            text += part + ("" if hyphen else " ")
        text = re.sub(r"^(\[\d+\]|\d{1,3}\.)\s*", "", re.sub(r"\s+", " ", text)).strip()
        if len(text) > 30 and re.search(r"(19|20)\d\d", text):
            joined.append(text)
    return joined
