"""Write references in BibTeX and APA style, and read the reference list at the end of a paper."""
import re
import unicodedata

PARTICLES = {"van", "von", "de", "der", "den", "da", "di", "del", "la", "le", "bin", "ibn", "al", "el", "dos", "ten"}


def _split_name(name):
    """"Rob van Dinter" -> ("van Dinter", "Rob"). Also accepts "Dinter, Rob"."""
    if "," in name:
        last, first = name.split(",", 1)
        return last.strip(), first.strip()
    words = name.split()
    start = len(words) - 1
    while start > 1 and words[start - 1].lower() in PARTICLES:
        start -= 1
    return " ".join(words[start:]), " ".join(words[:start])


def _initials(first):
    parts = []
    for word in first.split():
        pieces = [p for p in word.split("-") if p]
        parts.append("-".join(p[0].upper() + "." for p in pieces))
    return " ".join(parts)


def _apa_authors(authors):
    names = []
    for author in authors:
        last, first = _split_name(author)
        names.append(f"{last}, {_initials(first)}" if first else last)
    if len(names) > 20:
        return ", ".join(names[:19]) + ", . . . " + names[-1]
    if len(names) > 1:
        return ", ".join(names[:-1]) + ", & " + names[-1]
    return names[0] if names else ""


def apa(paper):
    who = _apa_authors(paper["authors"]) or "Unknown author"
    text = f"{who} ({paper.get('year') or 'n.d.'}). {paper['title'].rstrip('.')}."
    venue, pages = paper.get("venue") or "", paper.get("pages_cited") or ""
    if venue and re.match(r"(proceedings|findings|advances in)", venue, re.I):
        text += f" In {venue}" + (f" (pp. {pages})" if pages else "") + "."
    elif venue:
        text += f" {venue}" + (f", {pages}" if pages else "") + "."
    if paper.get("doi"):
        text += f" https://doi.org/{paper['doi']}"
    return text


def short_name(paper):
    """The way a paper is named in running text: "Sheng et al. 2022"."""
    authors = [_split_name(a)[0] for a in paper["authors"]]
    who = authors[0] if len(authors) == 1 else f"{authors[0]} & {authors[1]}" if len(authors) == 2 else f"{authors[0]} et al." if authors else paper["title"][:28]
    return f"{who} {paper['year']}" if paper.get("year") else who


def bibtex_key(paper):
    last = _split_name(paper["authors"][0])[0] if paper["authors"] else "unknown"
    word = next((w for w in re.findall(r"[A-Za-z]{4,}", paper["title"]) if w.lower() not in ("with", "from", "using", "towards", "this", "that")), "paper")
    last = unicodedata.normalize("NFKD", last)        # é becomes e
    return re.sub(r"[^A-Za-z0-9]", "", last).lower() + str(paper.get("year") or "") + word.lower()


def bibtex(paper):
    venue = paper.get("venue") or ""
    conference = bool(re.match(r"(proceedings|findings|advances in)", venue, re.I))
    kind = "inproceedings" if conference else "article" if venue else "misc"
    entries = [("title", "{" + paper["title"] + "}"),
               ("author", " and ".join(", ".join(x for x in _split_name(a) if x) for a in paper["authors"])),
               ("year", str(paper.get("year") or "")), ("booktitle" if conference else "journal", venue),
               ("pages", (paper.get("pages_cited") or "").replace("–", "--")), ("doi", paper.get("doi") or ""), ("note", paper.get("note") or "")]
    lines = ",\n".join(f"  {name} = {{{value}}}" for name, value in entries if value)
    return f"@{kind}{{{bibtex_key(paper)},\n{lines}\n}}"


def read_reference(text):
    """Split one entry of a reference list into authors, year, title and venue. Best effort: check before use."""
    text = re.sub(r"\s+", " ", text).strip()
    patterns = [
        r"^(?P<authors>.+?)[.,]? \(?(?P<year>(?:19|20)\d\d)[a-z]?\)?\. (?P<title>.+?[.?!])(?: (?P<venue>.+))?$",       # ACL and APA style
        r"^(?P<authors>.+?),? [“\"](?P<title>.+?)[,.]?[”\"],? (?P<venue>.+?),? (?P<year>(?:19|20)\d\d)\b.*$",           # IEEE style
    ]
    for pattern in patterns:
        match = re.match(pattern, text)
        if match:
            found = match.groupdict()
            raw = found["authors"]
            if re.search(r"[A-Z]\.(?:[ -]?[A-Z]\.)*(?:,|$| and| &)", raw) and re.match(r"^[^,]+, [A-Z]\.", raw):
                authors = [a.strip(" ,&") for a in re.findall(r"[^,]+, (?:[A-Z]\.[ -]?)+", raw)]                     # "Lewis, P., Perez, E."
            else:
                authors = [a.strip() for a in re.split(r",? and |,? & |, ", raw) if a.strip()]
            venue = re.sub(r"^[Ii]n ", "", (found.get("venue") or "").strip()).rstrip(".")
            return {"authors": authors, "year": int(found["year"]), "title": found["title"].rstrip("."), "venue": venue, "read": True}
    year = re.search(r"\b(19|20)\d\d\b", text)
    return {"authors": [], "year": int(year.group()) if year else None, "title": text, "venue": "", "read": False}
