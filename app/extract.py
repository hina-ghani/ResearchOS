"""Summaries and the nine fields: research problem, method, techniques, datasets, tools, metrics,
findings, limitations and future work.

Three rules from the project proposal are built in here:
1. every value keeps the sentence it came from;
2. a value that cannot be found is stored as empty and shown as "Not stated", never guessed;
3. everything starts as unverified, and only the user can mark it as verified.

Without a language model key this module looks for signal phrases ("we propose", "limited to") in the
sections where authors use them. With a key, llm.py fills the same fields and the same rules apply.
"""
import json
import re
from difflib import SequenceMatcher

import numpy as np

from . import llm
from .database import connect
from .language_models import embed
from .vocabulary import DATASET_STOPWORDS, METRICS, TECHNIQUES, TOOLS

FIELDS = ["Research problem", "Method", "Techniques", "Datasets", "Tools", "Metrics",
          "Main findings", "Limitations", "Future work"]
RULES = "rules"

OTHERS_WORK = r"related work|background|literature review|references|acknowledg|appendix"
APPENDIX = r"^[A-HJ-UWYZ](\.\d+)*\.? [A-Z]"       # "B.2 Extra results". I, V and X are left out: "V. Results" is a Roman number

# field: (sections to look in, sections to skip, signal phrases with points, how many sentences to keep)
SENTENCE_FIELDS = {
    "Research problem": (r"abstract|introduction", None, [
        (r"\b(lack|shortage|scarcity) of\b|\bdramatically limited\b|\bbottleneck\b", 3),
        (r"\bchallenging\b|\bdifficult\b|\bproblem\b|\bchallenge\b|\burgent need\b|\bpressing need\b", 2),
        (r"\b(neglect|overlook|unsuitable|not readily applicable|infeasible|expensive|time-consuming|arduous)\b", 3),
        (r"\brelatively (short|small|few)\b|\bstill in its infancy\b|\bremains? (an open|a|difficult|unclear|hard)\b", 3),
        (r"^(however|unfortunately|yet)\b", 2), (r"^(in this (paper|work)|we )", -3), (r"\bour (model|method|approach|results)\b", -3)], 1),
    "Method": (r"abstract|introduction|conclusion", None, [
        (r"\bwe (propose|present|introduce|design|develop|describe|have designed|have proposed)\b", 4),
        (r"\b(our|this) (approach|method|model|framework) (consists|uses|is|combines)\b", 4),
        (r"\bwe (create|release|construct|build|perform|train|report on|evaluate|show how)\b", 2),
        (r"\b(model|framework|approach|method|architecture|network|analysis|dataset|corpus)\b", 1),
        (r"\b(outperform|significantly|results show|improve)", -2), (r"\bcontributions (can|are)\b", -4), (r"^(\W*\w+\W+){1,11}\w+\W*$", -2)], 2),
    "Main findings": (r"abstract|conclusion|result|discussion|finding", None, [
        (r"\b(results|experiments|findings|evaluation|analysis|studies)\b.{0,70}\b(show|suggest|indicate|demonstrate|confirm)", 4),
        (r"\bwe (show|find|found|observe|demonstrate|conclude|achieve)\b", 3), (r"\b(does|do|did) not (work|improve|help|perform)\b", 3),
        (r"\b(outperform|better than|improve[sd]?|state-of-the-art|accurac(y|ies) of)\b", 2),
        (r"\d+(\.\d+)?\s?(%|percent|points)|F1? ?= ?0|0\.\d\d", 1), (r"\b(table|figure) \d", -3)], 2),
    "Limitations": (r".", OTHERS_WORK + r"|abstract|introduction", [
        (r"\b(is|are|was|were) (limited|restricted) to\b|\bbiased toward", 5),
        (r"\b(our|this|the) (method|approach|model|corpus|dataset|work|study|system|framework)\b.*\b(cannot|can not|is not|are not|uncapable|unable)\b", 4),
        (r"\b(limitation|shortcoming|drawback|draw-back)s?\b", 3), (r"\bstill (observe )?a (large|clear|big) gap\b", 4),
        (r"\bnot (captured|generic|expected to work|comparable)\b|\bcannot be applied\b|\bhard to generali[sz]e\b", 4),
        (r"\bonly (english|cover|consider|contain)|\benglish-only\b|\balmost entirely an english", 3),
        (r"\b(significant|clear|large) (loss|drop) in\b|\bperformance drop\b|\bnot be expected to work\b", 4),
        (r"\b(might|may) be (ineffective|biased|incomplete)\b", 3), (r"\b(previous|prior|existing|et al)\b", -3),
        (r"\b(outperform|overcome|address(es|ing)? th(is|ese))\b", -3)], 3),
    "Future work": (r".", OTHERS_WORK + r"|abstract", [
        (r"\b(in|for) (the )?future( work)?\b,?", 4), (r"\bfuture (work|efforts|research|studies|data collection)\b", 4),
        (r"\bwe (also )?(plan|aim|intend|hope) to\b|\bwe are (also )?interested in\b", 3),
        (r"\b(leave|left)\b.*\bto future\b", 4), (r"\bfurther (research|exploration|work|investigation)\b", 3),
        (r"\bencourag\w+ (future|further)\b", -4)], 3),
}
ENOUGH_POINTS = {"Research problem": 3, "Method": 4, "Main findings": 3.5, "Limitations": 4, "Future work": 4}


def analyse(paper_id):
    """Write the summary and fill the nine fields of one paper."""
    with connect() as db:
        paper = dict(db.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone())
        sentences = [dict(r) for r in db.execute("SELECT * FROM sentences WHERE paper_id = ? ORDER BY position", (paper_id,))]
    found = None
    if llm.available():
        try:
            found = llm.read_paper(paper, sentences, FIELDS)
        except llm.LLMProblem:
            found = None                              # fall back to the rules below, so the paper still gets analysed
    made_by = llm.name() if found else RULES
    summary, fields = found or (summarise(sentences), find_fields(sentences))
    with connect() as db:
        save_summary(db, paper_id, summary, made_by)
        save_fields(db, paper_id, fields, made_by)


def save_summary(db, paper_id, summary, made_by):
    db.execute("DELETE FROM summaries WHERE paper_id = ?", (paper_id,))
    db.executemany("INSERT INTO summaries (paper_id, heading, points, made_by) VALUES (?,?,?,?)",
                   [(paper_id, heading, json.dumps(points), made_by) for heading, points in summary])


def save_fields(db, paper_id, fields, made_by):
    """Values the user has verified or edited are never overwritten."""
    for name in FIELDS:
        value, sentence_ids = fields.get(name, ("", []))
        db.execute("""INSERT INTO fields (paper_id, name, value, sentence_ids, made_by) VALUES (?,?,?,?,?)
                      ON CONFLICT (paper_id, name) DO UPDATE SET value = excluded.value, sentence_ids = excluded.sentence_ids,
                      made_by = excluded.made_by, updated = CURRENT_TIMESTAMP, status = 'unverified'
                      WHERE status IN ('unverified', 'rejected')""", (paper_id, name, value, json.dumps(sentence_ids), made_by))


# ---------------------------------------------------------------- fields

def find_fields(sentences):
    fields = {name: _signal_sentences(name, sentences) for name in SENTENCE_FIELDS}
    own_work = [s for s in sentences if not re.search(OTHERS_WORK, s["section"], re.I)]
    fields["Techniques"] = _known_terms(TECHNIQUES, own_work, limit=6)
    fields["Tools"] = _known_terms(TOOLS, own_work, limit=5, least=1)
    fields["Metrics"] = _known_terms(METRICS, own_work, limit=6, least=1)
    fields["Datasets"] = _dataset_names(own_work)
    return fields


def signal_points(name, s):
    """How strongly a sentence sounds like this field: signal phrases, the right section, few citations."""
    points = sum(p for pattern, p in SENTENCE_FIELDS[name][2] if re.search(pattern, s["text"], re.I))
    if re.search(rf"\b{name.split()[-1][:8]}", s["section"], re.I):           # e.g. a "Limitations" section
        points += 2
    if s["section"].lower().startswith("abstract"):
        points += 1.5
    return points - 0.5 * len(re.findall(r"\(\w[^()]*\d{4}[a-z]?\)", s["text"]))   # citations point to other people's work


def _signal_sentences(name, sentences):
    look_in, skip, _, keep = SENTENCE_FIELDS[name]
    scored = []
    for s in sentences:
        if not re.search(look_in, s["section"], re.I) or (skip and re.search(skip, s["section"], re.I)) or re.match(APPENDIX, s["section"]):
            continue
        if not 6 <= len(s["text"].split()) <= 75:
            continue
        points = signal_points(name, s)
        if points >= ENOUGH_POINTS[name]:
            scored.append((points, s))
    chosen = []
    for _, s in sorted(scored, key=lambda item: (-item[0], item[1]["position"])):
        if len(chosen) < keep and not any(_same_message(s["text"], other["text"]) for other in chosen):
            chosen.append(s)
    chosen.sort(key=lambda s: s["position"])
    return " ".join(s["text"] for s in chosen), [s["id"] for s in chosen]


def _same_message(a, b):
    """True if two sentences share most of their words, as an abstract and an introduction often do."""
    a, b = set(re.findall(r"\w{4,}", a.lower())), set(re.findall(r"\w{4,}", b.lower()))
    return len(a & b) > 0.6 * min(len(a), len(b))


def _known_terms(vocabulary, sentences, limit, least=2):
    """Terms from a word list, most used first, each with the sentence that shows it in use."""
    found = []
    for term, pattern in vocabulary.items():
        hits = [s for s in sentences if re.search(pattern, s["text"])]
        ours = [s for s in hits if re.search(r"\b(we|our|us)\b", s["text"], re.I)]
        only_mentioned = all(re.search("introduction", s["section"], re.I) for s in hits)
        if len(hits) >= least and (ours or len(hits) >= 3) and not only_mentioned:
            found.append((len(hits) + 2 * len(ours), term, (ours or hits)[0]))
    found.sort(key=lambda item: -item[0])
    return _join_terms(found[:limit])


# A dataset's name: capitalised words such as "LIAR", "SQuAD 2.0", "Paper Field" or "Argument Facet Similarity".
WORD = r"(?:arXiv|[A-Z][\w-]*)"
NAME = rf"{WORD}(?: (?:{WORD}|\d[\d.]*))*"
KIND = r"(?:[Dd]ata ?[Ss]ets?|[Cc]orpus|[Cc]orpora|[Bb]enchmarks?|[Tt]reebank)"
CITED = r"(?: \([^()]*\))?"
DATASET_PATTERNS = [
    (rf"(?P<name>{NAME}){CITED} (?:[a-z-]+ )?{KIND}\b", 2),                                                # the LIAR dataset
    (rf"(?P<name>{NAME}){CITED},? (?:which is )?an? (?:[\w,-]+ ){{0,5}}?{KIND}\b", 3),                       # QASPER, a dataset of
    (rf"{KIND},? (?:called |named |as |such as )?(?P<name>{NAME})(?=[,.;]| \()", 3),                       # a new dataset, PROPANEWS,
    (rf"^(?P<name>{NAME}){CITED} (?:annotates?|contains?|consists?|comprises?|includes?|provides?) ", 2),   # EBM-NLP annotates
    (rf"[Rr]efer to (?:this|the) .{{3,40}}? as (?P<name>{NAME})", 3),
]
DATASET_LIST = re.compile(rf"(?P<names>{NAME}(?:, {NAME})*,? and {NAME}) (?:[a-z-]+ )?(?:datasets|corpora|benchmarks)\b")   # the arXiv and PubMed datasets


def _dataset_names(sentences):
    """Names that stand where a dataset's name would stand. If there are none, the sentence that describes the data."""
    text = " ".join(s["text"] for s in sentences)
    points, first = {}, {}
    known = [p for words in (TECHNIQUES, METRICS, TOOLS) for p in words.values()]

    def add(name, value, sentence):
        name = re.sub(rf"^(?:(?:{'|'.join(DATASET_STOPWORDS)}) )+", "", name).strip(" -.")
        plain_word = re.fullmatch(r"[A-Z][a-z]+", name)
        in_middle = re.search(rf"[a-z,] {re.escape(name)}\b", text)         # not only at the start of a sentence
        if len(name) < 3 or name in DATASET_STOPWORDS or name.isdigit() or (plain_word and not in_middle):
            return
        if any(re.fullmatch(p, name) for p in known):
            return
        if len(re.findall(rf"\b{re.escape(name)}\b", text)) < 2 and f"the {name}" not in text:
            return
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        points[key] = points.get(key, 0) + value
        first.setdefault(key, (name, sentence))

    for s in sentences:
        for pattern, value in DATASET_PATTERNS:
            for match in re.finditer(pattern, s["text"]):
                name = match.group("name")
                rest = s["text"][match.start("name") + len(name):]
                add(name + (re.match(r" (?:Corpus|Dataset|Benchmark|Treebank)", rest) or [""])[0], value, s)   # "... Fake News Corpus"
        for match in DATASET_LIST.finditer(s["text"]):
            for name in re.split(r",? and |, ", match.group("names")):
                add(name, 2, s)
    for key in sorted(points, key=points.get):                             # a misprint such as "FakeNewAMT" is not another dataset
        if any(k != key and len(key) > 6 and points[k] >= points[key] and SequenceMatcher(None, k, key).ratio() > 0.93 for k in points):
            points.pop(key)
    for key in list(points):                                               # "AFS" stands for "Argument Facet Similarity"
        short = "".join(w[0] for w in first[key][0].split()).lower()
        if len(short) > 2 and short in points and short != key:
            points[key] += points.pop(short)
    if points:
        ranked = sorted(points, key=lambda k: -points[k])[:6]
        return _join_terms([(0, *first[k]) for k in ranked])
    data = [s for s in sentences if re.search(r"\bdata", s["section"], re.I) and re.search(KIND, s["text"]) and 8 <= len(s["text"].split()) <= 45
            and re.search(r"\bwe\b", s["text"], re.I)]
    return (data[0]["text"], [data[0]["id"]]) if data else ("", [])


def _join_terms(found):
    ids = []
    for _, _, sentence in found:
        if sentence["id"] not in ids:
            ids.append(sentence["id"])
    return ", ".join(term for _, term, _ in found), ids


# ---------------------------------------------------------------- summary

def summarise(sentences):
    """A short overview from the abstract, then the most central sentence of each main section."""
    overview = _overview(sentences)
    result = [("In short", [{"text": s["text"], "sentence_ids": [s["id"]]} for s in overview])]
    sections, order = {}, []
    for s in sentences:
        name = _main_section(s["section"], sentences)
        if re.search(r"abstract|front matter|ethic|broader impact|" + OTHERS_WORK, name, re.I) or re.match(APPENDIX, name):
            continue
        if name not in sections:
            sections[name] = []
            order.append(name)
        sections[name].append(s)
    used = {s["id"] for s in overview}
    for name in order[:9]:
        usable = [s for s in sections[name] if 9 <= len(s["text"].split()) <= 45 and s["id"] not in used
                  and not re.search(r"\b(Table|Figure|Section|Appendix) \d|et al", s["text"])]
        if len(usable) < 2:
            continue
        vectors = embed([s["text"] for s in usable])
        centre = vectors.mean(axis=0)
        best = np.argsort(-(vectors @ centre))[:2 if len(usable) > 12 else 1]
        points = [usable[i] for i in sorted(best)]
        result.append((name, [{"text": s["text"], "sentence_ids": [s["id"]]} for s in points]))
    return result


def _overview(sentences):
    abstract = [s for s in sentences if s["section"].lower().startswith("abstract")] or sentences[:12]
    chosen = []
    for name in ("Research problem", "Method", "Main findings"):
        _, _, signals, _ = SENTENCE_FIELDS[name]
        rest = [s for s in abstract if s not in chosen and len(s["text"].split()) >= 6]
        if rest:
            chosen.append(max(rest, key=lambda s: sum(p for pattern, p in signals if re.search(pattern, s["text"], re.I))))
    return sorted(chosen, key=lambda s: s["position"])


def _main_section(section, sentences):
    """"4.2 Results" belongs to the section that starts with "4 "."""
    number = re.match(r"^(\d+)\.\d", section)
    if number:
        for s in sentences:
            if re.match(rf"^{number.group(1)}\.? ", s["section"]):
                return s["section"]
        return section
    return section
