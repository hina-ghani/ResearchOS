"""Compare two to five papers side by side, and look for candidate research gaps between them."""
import csv
import io
import json
import re

from .citations import short_name
from .extract import APPENDIX, FIELDS, OTHERS_WORK, signal_points

LEAST, MOST = 2, 5


def table(db, user_id, paper_ids):
    """One column per paper, one row per field. Every filled cell keeps the page its value came from."""
    papers = []
    for paper_id in paper_ids:
        row = db.execute("SELECT * FROM papers WHERE id = ? AND user_id = ? AND status = 'ready'", (paper_id, user_id)).fetchone()
        if not row:
            continue
        paper = {**dict(row), "authors": json.loads(row["authors"])}
        cells = {f["name"]: field_with_sources(db, f) for f in db.execute("SELECT * FROM fields WHERE paper_id = ?", (paper_id,))}
        papers.append({"id": paper_id, "title": paper["title"], "year": paper["year"], "name": short_name(paper), "cells": cells})
    return {"fields": FIELDS, "papers": papers, "observations": observations(papers)}


def field_with_sources(db, field):
    sources = [dict(r) for i in json.loads(field["sentence_ids"])
               for r in db.execute("SELECT id AS sentence_id, page, section, text FROM sentences WHERE id = ?", (i,))]
    return {"name": field["name"], "value": field["value"], "status": field["status"], "made_by": field["made_by"], "sources": sources}


def _terms(paper, field):
    cell = paper["cells"].get(field)
    if not cell or not cell["value"] or cell["status"] == "rejected" or len(cell["value"]) > 200:
        return []
    return [t.strip() for t in cell["value"].split(",") if t.strip()]


def _count(papers, field):
    """How many papers use each term: {"accuracy": ("Accuracy", 4)}."""
    counts = {}
    for paper in papers:
        for term in {t.lower(): t for t in _terms(paper, field)}.values():
            name, n = counts.get(term.lower(), (term, 0))
            counts[term.lower()] = (name, n + 1)
    return counts


def observations(papers):
    """Plain statements worked out from the table. Nothing here is generated text."""
    if len(papers) < LEAST:
        return []
    notes = []
    shared = [name for name, n in _count(papers, "Datasets").values() if n > 1]
    if shared:
        notes.append({"kind": "same", "text": f"More than one of these papers uses {_and(shared)}, so results on it can be set side by side."})
    else:
        notes.append({"kind": "careful", "text": "No dataset is shared by two of these papers. Their scores were measured on different data, so they cannot be ranked against each other."})
    common = sorted(((n, name) for name, n in _count(papers, "Metrics").values() if n > 1), reverse=True)[:2]
    if common:
        notes.append({"kind": "same", "text": "Most often reported: " + _and([f"{name.lower() if name[1:].islower() else name} ({n} of {len(papers)} papers)" for n, name in common]) + "."})
    empty = [p["name"] for p in papers if not p["cells"].get("Limitations", {}).get("value")]
    if empty:
        notes.append({"kind": "careful", "text": f"No limitation was found in {_and(empty)}. That can mean the authors did not state one, or that the app missed it."})
    return notes


def _and(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def as_csv(comparison):
    """The same table as a file for Excel or Google Sheets, with page numbers in brackets."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Field"] + [p["name"] for p in comparison["papers"]])
    for name in comparison["fields"]:
        row = [name]
        for paper in comparison["papers"]:
            cell = paper["cells"].get(name)
            if not cell or not cell["value"] or cell["status"] == "rejected":
                row.append("Not stated")
                continue
            pages = sorted({s["page"] for s in cell["sources"]})
            value = f"{cell['value']} [p. {', '.join(map(str, pages))}]" if pages else cell["value"]
            row.append("'" + value if value[0] in "=+-@" else value)      # stops a spreadsheet from running it as a formula
        writer.writerow(row)
    return "\ufeff" + out.getvalue()


# ---------------------------------------------------------------- research gaps

# theme: (words that show a sentence is about it, how the candidate gap is worded)
THEMES = {
    "Other languages": (r"\b(other|more|different|multiple) languages\b|\bnon-english\b|\benglish-only\b|\bonly english\b|\benglish-language\b|multi-?lingual|cross-lingual",
                        "Repeat this kind of study in a language other than English."),
    "Other topics and domains": (r"\b(other|new|unseen|different|across|broader|unfamiliar)( \w+)? (domain|topic|genre)|cross-(domain|topic)|within-domain|domain-dependent|\bgenerali[sz]e",
                                 "Test whether the methods still work on topics or domains they were not trained on."),
    "Broader data": (r"temporal period|limited number of|biased toward|\b(small|limited|more|larger|further|future) (amounts? of |quantities of )?(training )?(data|dataset|corpus|sample)|data collection",
                     "Collect data from a wider range of periods, places or sources."),
    "Text combined with other media": (r"multi-?modal|\bimages?\b|\bvideos?\b|figures (and|or) tables|tables (and|or) figures", "Include figures, tables or images, not only the text."),
    "Distance from human performance": (r"\bgap\b.*\bhuman|\bhuman\b.*\bgap\b|human(-level)? performance", "Study what people do on this task that the systems still miss."),
    "Judging quality": (r"human evaluation|\bnuances\b|\bcoherence\b|expert (human )?(evaluation|judg)", "Evaluate with human judges where automatic scores fall short."),
    "Fact checking and outside knowledge": (r"fact[- ](check|verif)|knowledge (base|source|graph)|historical news|background knowledge|outside knowledge",
                                            "Combine the method with fact checking or outside knowledge."),
    "Techniques not covered yet": (r"\b(other|more|all types of|additional) (\w+ )?techniques|not generic enough", "Extend the method to the types and techniques it does not cover yet."),
}
OTHER = "Other things the authors mention"


def candidate_gaps(db, user_id, paper_ids):
    """1. Collect the limitation and future-work sentences. 2. Group them by theme. 3. Count the papers in each group.

    Grouping by meaning vectors was tried first. It filed "extend our approach to other languages" under
    images and tables, so the themes are now recognised by words, which anyone can read and correct.
    """
    comparison = table(db, user_id, paper_ids)
    papers = comparison["papers"]
    statements = []
    for paper in papers:
        rows = [dict(r) for r in db.execute("SELECT id AS sentence_id, page, section, text FROM sentences WHERE paper_id = ?", (paper["id"],))]
        kept = {s["sentence_id"] for f in ("Limitations", "Future work") for s in paper["cells"].get(f, {}).get("sources", [])
                if paper["cells"][f]["status"] != "rejected"}
        for s in rows:
            if s["sentence_id"] in kept or (_is_statement(s)):
                statements.append({**s, "paper_id": paper["id"], "paper": paper["name"]})
    groups = {}
    for s in statements:
        themes = [t for t, (words, _) in THEMES.items() if re.search(words, s["text"], re.I)]
        for theme in themes or [OTHER]:                # one sentence can belong to more than one theme
            groups.setdefault(theme, []).append(s)
    gaps = [{"theme": theme, "text": THEMES[theme][1] if theme in THEMES else "", "papers": sorted({s["paper"] for s in evidence}), "evidence": evidence[:6]}
            for theme, evidence in groups.items()]
    gaps.sort(key=lambda g: (g["theme"] == OTHER, -len(g["papers"]), -len(g["evidence"])))
    return {"papers": [{k: p[k] for k in ("id", "name", "title")} for p in papers], "gaps": gaps, "matrix": method_matrix(papers)}


def _is_statement(s):
    if re.search(OTHERS_WORK, s["section"], re.I) or re.match(APPENDIX, s["section"]) or not 8 <= len(s["text"].split()) <= 75:
        return False
    return any(signal_points(name, s) >= 5 for name in ("Limitations", "Future work") if not re.search("abstract|introduction", s["section"], re.I))


def method_matrix(papers):
    """Which technique appears together with which dataset. Empty squares are combinations nobody in this selection reports."""
    everyday = {"pre-training", "fine-tuning", "crowdsourcing"}

    def first_few(field, each):
        """The leading terms of every paper in turn, so that each paper is represented."""
        names = {}
        for paper in papers:
            for term in [t for t in _terms(paper, field) if t.lower() not in everyday][:each]:
                names.setdefault(term.lower(), term)
        return list(names.values())

    datasets = first_few("Datasets", 2)
    rows = []
    for technique in first_few("Techniques", 3):
        rows.append({"technique": technique, "papers": [
            [p["name"] for p in papers if technique.lower() in map(str.lower, _terms(p, "Techniques")) and d.lower() in map(str.lower, _terms(p, "Datasets"))]
            for d in datasets]})
    rows.sort(key=lambda r: -sum(bool(x) for x in r["papers"]))
    return {"datasets": datasets, "rows": rows}
