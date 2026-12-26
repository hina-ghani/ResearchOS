// All screens: overview, papers, one paper, ask, compare, gaps and notes.
import { api, button, copy, dialog, field, fill, h, plural, say, show } from "./ui.js";
import { closeSource, openPage, openSentence, sourceChip, sourceChips } from "./source.js";

const STATUS = { waiting: "Waiting", reading: "Reading the text", indexing: "Building the search index", analysing: "Finding the key details", ready: "Ready", failed: "Could not be read" };
let timer = null;
export const stopWatching = () => clearTimeout(timer);

/** While papers are being read, look again every second. */
function watch(papers, again) {
  stopWatching();
  if (papers.some((p) => !["ready", "failed"].includes(p.status))) timer = setTimeout(() => again().catch(() => {}), 1000);
}

const addSamples = () => button("Add the 10 sample papers", async () => {
  const { added } = await api("/samples", { method: "POST" });
  say(added ? `${plural(added, "sample paper")} added` : "The sample papers are already in your library");
  location.hash = "#/papers";
  if (location.hash === "#/papers") window.dispatchEvent(new HashChangeEvent("hashchange"));
}, { class: "quiet" });

function dropZone(done, projectId = null) {
  const input = h("input", { type: "file", accept: "application/pdf,.pdf", multiple: true, class: "hidden-input", onchange: () => send(input.files) });
  const zone = h("label", { class: "drop" }, input, h("strong", {}, "Drop PDF files here"), h("span", {}, "or press to choose them. Up to 20 MB each."));
  async function send(files) {
    for (const file of files) {
      const form = new FormData();
      form.append("file", file);
      if (projectId) form.append("project_id", projectId);
      try {
        await api("/papers", { method: "POST", body: form });
        say(`${file.name} added`);
      } catch (problem) {
        say(problem.message, true);
      }
    }
    input.value = "";
    await done();
  }
  zone.send = send;                                  // app.js calls this when a file is dropped anywhere on the page
  return zone;
}

const emptyLibrary = (again) => h("div", { class: "empty" }, h("h1", {}, "Add your first paper"),
  h("p", {}, "The app reads the text, finds the key details and gets it ready for questions. That takes a few seconds per paper."), dropZone(again), h("p", {}, addSamples()));

function askBox(value = "") {
  const input = h("input", { type: "text", name: "q", value, required: true, minLength: 3, maxLength: 500, placeholder: "Ask your papers a question", "aria-label": "Your question", autocomplete: "off" });
  return { input, form: (onAsk, ...more) => h("form", { class: "ask-box", onsubmit: (event) => { event.preventDefault(); onAsk(input.value.trim()); } }, input, h("button", { type: "submit" }, "Ask"), ...more) };
}

// ---------------------------------------------------------------- overview

export async function overview() {
  const [{ papers }, comparisons, gaps, notes] = await Promise.all([api("/papers"), api("/comparisons"), api("/gaps"), api("/notes")]);
  if (!papers.length) return show(emptyLibrary(overview));
  const working = papers.filter((p) => p.status !== "ready");
  const ready = papers.filter((p) => p.status === "ready");
  const toCheck = ready.filter((p) => p.checked < p.found).sort((a, b) => b.checked / b.found - a.checked / a.found);
  const found = ready.reduce((n, p) => n + p.found, 0);
  const checked = ready.reduce((n, p) => n + p.checked, 0);
  const correct = ready.reduce((n, p) => n + p.correct, 0);
  const list = (title, items, empty) => h("section", {}, h("h2", {}, title), items.length ? h("ul", { class: "plain" }, items) : h("p", { class: "small" }, empty));
  show(
    h("h1", {}, "Overview"),
    askBox().form((q) => { location.hash = `#/ask?q=${encodeURIComponent(q)}`; }),
    working.length > 0 && h("section", {}, h("h2", {}, "Being read"), h("ul", { class: "plain" }, working.map((p) => h("li", {}, h("span", { class: "paper-words" }, p.title), statusLine(p, overview))))),
    h("div", { class: "columns" },
      h("section", {}, h("h2", {}, "Papers to check"),
        h("p", { class: "small" }, `You have checked ${checked} of the ${found} details found in ${plural(ready.length, "paper")}.${checked ? ` ${correct} ${correct === 1 ? "was" : "were"} right as found (${Math.round(100 * correct / checked)}%).` : ""}`),
        h("ul", { class: "plain" }, toCheck.slice(0, 6).map((p) => h("li", {}, h("a", { href: `#/papers/${p.id}/details`, class: "paper-words" }, p.title), progress(p)))),
        toCheck.length > 6 && h("a", { href: "#/papers" }, `See all ${ready.length} papers`)),
      h("div", {},
        list("Saved comparisons", comparisons.slice(0, 4).map((c) => h("li", {}, h("a", { href: `#/compare/${c.papers}` }, c.name), h("small", {}, plural(c.papers.length, "paper")))), "Compare two to five papers and save the table here."),
        list("Gaps you kept", gaps.slice(0, 4).map((g) => h("li", {}, h("a", { href: "#/gaps" }, g.text))), "Gaps you keep from a comparison appear here."),
        list("Latest notes", notes.slice(0, 4).map((n) => h("li", {}, h("a", { href: "#/notes" }, n.text.length > 90 ? n.text.slice(0, 90) + "…" : n.text), n.paper && h("small", {}, n.paper))), "Press a yellow label, then “Add note”, to keep a passage."))));
  watch(papers, overview);
}

function progress(p) {
  const bar = h("progress", { max: Math.max(p.found, 1), value: p.checked, "aria-label": "Details checked" });
  return h("span", { class: "progress" }, bar, h("small", {}, `${p.checked} of ${p.found} checked`));
}

function statusLine(p, again) {
  if (p.status === "ready") return null;
  return h("div", { class: `status ${p.status}` }, h("span", {}, p.status === "failed" ? p.problem : STATUS[p.status]),
    p.status === "failed" && button("Try again", async () => { await api(`/papers/${p.id}/read-again`, { method: "POST" }); await again(); }, { class: "quiet small" }));
}

// ---------------------------------------------------------------- papers

const chosen = new Set();

export async function library(options = new URLSearchParams()) {
  const { papers, projects } = await api("/papers");
  if (!papers.length) return show(emptyLibrary(() => library(options)));
  for (const id of chosen) if (!papers.some((p) => p.id === id)) chosen.delete(id);
  const project = +options.get("project") || null;
  const tag = options.get("tag");
  const link = (change) => {
    const next = new URLSearchParams(options);
    for (const [k, v] of Object.entries(change)) v ? next.set(k, v) : next.delete(k);
    return `#/papers${next.size ? "?" + next : ""}`;
  };
  const inView = papers.filter((p) => (!project || p.project_id === project) && (!tag || p.tags.includes(tag)));
  const tags = [...new Set(papers.flatMap((p) => p.tags))].sort();
  const bar = h("div", { class: "selection" });
  const refreshBar = () => {
    const ids = [...chosen];
    bar.hidden = !ids.length;
    const enough = ids.length >= 2 && ids.length <= 5;
    fill(bar, h("strong", {}, `${plural(ids.length, "paper")} selected`),
      h("button", { type: "button", disabled: !enough, onclick: () => { location.hash = `#/compare/${ids}`; } }, "Compare"),
      h("button", { type: "button", class: "quiet", disabled: !enough, onclick: () => { location.hash = `#/gaps/${ids}`; } }, "Find gaps"),
      h("a", { class: "button quiet", href: `/api/citations?style=bibtex&papers=${ids}` }, "BibTeX"),
      h("a", { class: "button quiet", href: `/api/citations?style=apa&papers=${ids}` }, "APA"),
      !enough && h("span", { class: "small" }, "Choose two to five papers to compare."),
      h("button", { type: "button", class: "link", onclick: () => { chosen.clear(); library(options); } }, "Clear"));
  };
  const rows = h("ul", { class: "papers" });
  const draw = (words = "") => {
    const wanted = inView.filter((p) => `${p.title} ${p.authors.join(" ")} ${p.year} ${p.tags}`.toLowerCase().includes(words.toLowerCase()));
    fill(rows, wanted.map((p) => h("li", {},
      h("input", { type: "checkbox", checked: chosen.has(p.id), disabled: p.status !== "ready", "aria-label": `Select ${p.title}`,
        onchange: (event) => { event.target.checked ? chosen.add(p.id) : chosen.delete(p.id); refreshBar(); } }),
      h("div", {}, h("a", { href: `#/papers/${p.id}`, class: "paper-words title" }, p.title),
        h("div", { class: "small" }, [p.authors.length > 3 ? p.authors.slice(0, 3).join(", ") + " and others" : p.authors.join(", "), p.year].filter(Boolean).join(", ")),
        p.tags.length > 0 && h("div", { class: "tags" }, p.tags.map((t) => h("a", { href: link({ tag: t }), class: "tag" }, t))), statusLine(p, () => library(options))),
      p.status === "ready" && progress(p))), !wanted.length && h("li", {}, "No paper matches."));
  };
  draw();
  refreshBar();
  show(h("div", { class: "head" }, h("h1", {}, "Papers"), h("div", { class: "row" },
      button("New project", () => dialog("New project", field("Name", { name: "name", required: true, maxLength: 80 }), async (form) => {
        const made = await api("/projects", { method: "POST", body: { name: form.get("name") } });
        location.hash = `#/papers?project=${made.id}`;
      }), { class: "quiet" }), !papers.some((p) => p.filename === "P17-2067.pdf") && addSamples())),
    dropZone(() => library(options), project),
    h("div", { class: "filters" },
      h("div", { class: "tabs" }, h("a", { href: link({ project: null, tag: null }), "aria-current": !project ? "page" : null }, "All papers"),
        projects.map((p) => h("a", { href: link({ project: p.id, tag: null }), "aria-current": project === p.id ? "page" : null }, p.name))),
      project && h("span", { class: "row" }, projectButtons(projects.find((p) => p.id === project))),
      h("input", { type: "search", placeholder: "Filter by title, author or tag", "aria-label": "Filter papers", oninput: (event) => draw(event.target.value) })),
    tag && h("p", { class: "small" }, `Showing papers tagged “${tag}”. `, h("a", { href: link({ tag: null }) }, "Show all")),
    !tag && tags.length > 0 && h("div", { class: "tags" }, tags.map((t) => h("a", { href: link({ tag: t }), class: "tag" }, t))),
    bar, rows);
  watch(papers, () => library(options));
}

function projectButtons(project) {
  if (!project) return null;
  return [button("Rename", () => dialog("Rename project", field("Name", { name: "name", value: project.name, required: true }), async (form) => {
    await api(`/projects/${project.id}`, { method: "PATCH", body: { name: form.get("name") } });
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  }), { class: "link" }), button("Delete project", () => dialog("Delete this project?", h("p", {}, "Only the group is removed. Its papers stay in your library."), async () => {
    await api(`/projects/${project.id}`, { method: "DELETE" });
    location.hash = "#/papers";
  }, "Delete project"), { class: "link" })];
}

// ---------------------------------------------------------------- one paper

export async function paper(id, tab = "summary") {
  const p = await api(`/papers/${id}`);
  const again = () => paper(id, tab);
  if (p.status !== "ready") {
    show(h("h1", { class: "paper-words" }, p.title), statusLine(p, again) || "", p.status === "failed" && deleteButton(p));
    return watch([p], again);
  }
  const { projects } = await api("/papers");
  const tabs = { summary: ["Summary", () => summary(p)], details: ["Key details", () => details(p, again)], references: [`References (${p.references.length})`, () => references(p)], notes: ["Notes", () => paperNotes(p)] };
  show(h("div", { class: "paper-head" },
      h("h1", { class: "paper-words" }, p.title),
      h("p", {}, p.authors.join(", ") || "Unknown author", p.year ? ` (${p.year})` : ""),
      p.venue && h("p", { class: "small" }, p.venue),
      h("div", { class: "row" }, button("Open the paper", () => openPage(p), { class: "quiet small" }), button("Copy APA", () => copy(p.apa, "APA reference"), { class: "quiet small" }), button("Copy BibTeX", () => copy(p.bibtex, "BibTeX entry"), { class: "quiet small" }),
        button("Edit details", () => editPaper(p, projects, again), { class: "quiet small" }), button("Read again", async () => { await api(`/papers/${id}/read-again`, { method: "POST" }); await again(); }, { class: "quiet small" }), deleteButton(p))),
    h("div", { class: "tabs" }, Object.entries(tabs).map(([key, [name]]) => h("a", { href: `#/papers/${id}/${key}`, "aria-current": key === tab ? "page" : null }, name))),
    await (tabs[tab] || tabs.summary)[1]());
}

const deleteButton = (p) => button("Delete", () => dialog("Delete this paper?", h("p", {}, "The PDF, its details and its search index are removed. This cannot be undone. Your notes stay."), async () => {
  await api(`/papers/${p.id}`, { method: "DELETE" });
  closeSource();
  location.hash = "#/papers";
}, "Delete paper"), { class: "quiet small" });

function editPaper(p, projects, done) {
  const select = h("select", { name: "project_id" }, h("option", { value: "" }, "No project"), projects.map((x) => h("option", { value: x.id, selected: x.id === p.project_id }, x.name)));
  dialog("Edit details", [field("Title", { name: "title", value: p.title, required: true }), field("Authors", { name: "authors", value: p.authors.join("; ") }, "Separate names with ;"),
    h("div", { class: "row" }, field("Year", { name: "year", type: "number", value: p.year || "" }), field("Pages", { name: "pages_cited", value: p.pages_cited })),
    field("Published in", { name: "venue", value: p.venue }), field("DOI", { name: "doi", value: p.doi }), field("Tags", { name: "tags", value: p.tags.join(", ") }, "Separate tags with a comma"),
    h("label", { class: "field" }, h("span", {}, "Project"), select)], async (form) => {
    const text = (name) => form.get(name).trim();
    await api(`/papers/${p.id}`, { method: "PATCH", body: { title: text("title"), authors: text("authors").split(";"), year: +text("year") || null, pages_cited: text("pages_cited"), venue: text("venue"),
      doi: text("doi").replace(/^https?:\/\/doi\.org\//, ""), tags: text("tags").split(","), project_id: +form.get("project_id") || null } });
    await done();
  });
}

function summary(p) {
  const made = p.summary[0]?.made_by;
  return h("div", { class: "summary" }, h("p", { class: "small" }, made === "rules" ? "These are the authors' own sentences, chosen by the app. Press a yellow label to see each one on its page." : `Written by ${made}. Check it against the pages.`),
    p.summary.map((part) => h("section", {}, h("h2", {}, part.heading), part.points.map((point) => h("p", { class: made === "rules" ? "paper-words" : "" }, point.text, " ", sourceChips(point.sources), !point.sources.length && h("span", { class: "warn" }, "source not found"))))));
}

function details(p, again) {
  const checked = p.fields.filter((f) => f.status !== "unverified").length;
  return h("div", {}, h("p", { class: "small" }, `${checked} of ${p.fields.length} checked by you. Open the source, then confirm, edit or reject each value.`), h("div", { class: "details" }, p.fields.map((f) => detail(p, f, again))));
}

function detail(p, f, again) {
  const save = (body) => api(`/papers/${p.id}/fields/${encodeURIComponent(f.name)}`, { method: "PATCH", body }).then(again);
  const labels = { unverified: "Not checked yet", verified: "Checked", edited: "Edited by you", rejected: "Rejected" };
  const box = h("article", { class: `detail ${f.status}` });
  const view = () => fill(box, 
    h("div", { class: "detail-name" }, h("h3", {}, f.name), h("span", { class: `state ${f.status}` }, f.value || f.status !== "unverified" ? labels[f.status] : "")),
    h("div", {}, f.value ? h("p", { class: f.status === "edited" ? "" : "paper-words" }, f.value, " ", sourceChips(f.sources)) : h("p", { class: "missing" }, "Not stated"),
      f.value && !f.sources.length && f.status === "unverified" && h("p", { class: "warn" }, "No matching sentence was found in the paper. Check this value before you use it."),
      h("div", { class: "row" }, f.value && f.status !== "verified" && button("Confirm", () => save({ status: "verified" }), { class: "quiet small" }),
        button(f.value ? "Edit" : "Add a value", edit, { class: "quiet small" }), f.value && f.status !== "rejected" && button("Reject", () => save({ status: "rejected" }), { class: "quiet small" }))));
  const edit = () => {
    const area = h("textarea", { rows: 4, value: f.value, "aria-label": f.name });
    fill(box, h("div", { class: "detail-name" }, h("h3", {}, f.name)), h("div", {}, area, h("div", { class: "row" }, button("Save", () => save({ value: area.value }), { class: "small" }), button("Cancel", view, { class: "quiet small" }))));
    area.focus();
  };
  view();
  return box;
}

function references(p) {
  if (!p.references.length) return h("p", {}, "No reference list was found in this paper.");
  return h("div", {}, h("div", { class: "row" }, h("a", { class: "button quiet small", href: `/api/citations?style=bibtex&references_of=${p.id}` }, "Download BibTeX"), h("a", { class: "button quiet small", href: `/api/citations?style=apa&references_of=${p.id}` }, "Download APA")),
    h("p", { class: "small" }, "Read automatically from the end of the paper. Check an entry before you cite it."), h("ol", { class: "references" }, p.references.map((r) => h("li", { class: "paper-words" }, r.text))));
}

async function paperNotes(p) {
  const notes = await api(`/notes?paper_id=${p.id}`);
  const area = h("textarea", { rows: 3, placeholder: "Write a note about this paper", "aria-label": "New note" });
  return h("div", {}, area, h("div", { class: "row" }, button("Save note", async () => {
    if (!area.value.trim()) return;
    await api("/notes", { method: "POST", body: { text: area.value, paper_id: p.id } });
    await paper(p.id, "notes");
  }, { class: "small" })), noteList(notes, () => paper(p.id, "notes")));
}

// ---------------------------------------------------------------- ask

export async function ask(options) {
  const { papers, projects } = await api("/papers");
  if (!papers.length) return show(emptyLibrary(() => ask(options)));
  const result = h("div", { class: "result", "aria-live": "polite" });
  const box = askBox(options.get("q") || "");
  const scope = h("select", { "aria-label": "Papers to search" }, h("option", { value: "" }, "All papers"), projects.map((p) => h("option", { value: p.id }, p.name)));
  const ids = () => (scope.value ? papers.filter((p) => p.project_id === +scope.value).map((p) => p.id) : []);
  const wait = () => fill(result, h("p", { class: "working" }, "Reading the closest passages"));
  const run = async (question) => {
    if (!question) return;
    history.replaceState(null, "", `#/ask?q=${encodeURIComponent(question)}`);
    wait();
    try {
      fill(result, answerView(await api("/ask", { method: "POST", body: { question, papers: ids() } })));
    } catch (problem) {
      fill(result, h("p", { class: "warn" }, problem.message));
    }
  };
  const find = async (mode) => {
    const question = box.input.value.trim();
    if (!question) return box.input.focus();
    wait();
    const { passages } = await api(`/search?mode=${mode}&papers=${ids()}&q=${encodeURIComponent(question)}`);
    const ways = { best: "Best match", keyword: "Same words", meaning: "Same meaning" };
    const about = { best: "Both ways of searching together, then the closest passages are read again and put in order.", keyword: "Only passages that share words with the question. This is ordinary keyword search.", meaning: "Only the meaning is compared, even if no word is the same." };
    fill(result, h("div", { class: "tabs" }, Object.entries(ways).map(([key, name]) => h("button", { type: "button", class: "tab", "aria-pressed": key === mode, onclick: () => find(key) }, name))),
      h("p", { class: "small" }, about[mode]), passages.length ? h("ol", { class: "passages" }, passages.map((p) => h("li", {}, h("div", { class: "passage-head" }, sourceChip({ sentence_id: p.sentence_id, page: p.page }, p.name), h("small", {}, p.section)), h("p", { class: "paper-words" }, p.text)))) : h("p", {}, "No passage matches."));
  };
  show(h("h1", {}, "Ask"), box.form(run, button("Find passages", () => find("best"), { class: "quiet" })), h("div", { class: "row small" }, "Search in ", scope), result);
  options.get("q") ? run(options.get("q")) : (result.append(suggestions(papers, (q) => { box.input.value = q; run(q); })), box.input.focus());
}

function suggestions(papers, pick) {
  const examples = papers.some((p) => /fake news/i.test(p.title)) ? ["Does style-based fake news detection work?", "What happens when a fake news classifier is tested on a different domain?", "Which papers only cover English?", "How accurate is fake news detection in Urdu?"]
    : ["What problem do these papers try to solve?", "What are the limitations?", "Which datasets are used?"];
  return h("div", { class: "suggestions" }, h("p", { class: "small" }, "For example"), examples.map((q) => h("button", { type: "button", class: "suggestion", onclick: () => pick(q) }, q)));
}

function answerView(a) {
  const passages = h("ol", { class: "passages" }, a.passages.map((p) => h("li", {},
    h("div", { class: "passage-head" }, sourceChip(p.sentences.find((s) => s.strong) || p.sentences[0], p.name), h("small", {}, p.section)),
    h("p", { class: "paper-words" }, p.sentences.map((s) => [s.strong ? h("mark", { onclick: () => openSentence(s.sentence_id), title: "Show this in the paper" }, s.text) : s.text, " "])))));
  if (!a.found) {
    return h("div", {}, h("div", { class: "answer none" }, h("h2", {}, a.missing.length ? `Your papers never mention ${a.missing.map((w) => `“${w}”`).join(" or ")}` : "No clear answer in your papers"),
      h("p", {}, "None of the closest passages answers this directly, so the app is not guessing. Try other words, or add a paper on this topic.")),
      h("details", {}, h("summary", {}, "Show the closest passages"), passages));
  }
  const names = Object.fromEntries(a.passages.map((p) => [p.paper_id, p.name]));
  const save = button("Save as note", async () => {
    const text = `${a.question}\n\n${a.text || a.quotes.map((q) => `“${q.text}”`).join("\n")}`;
    await api("/notes", { method: "POST", body: { text, sentence_id: a.quotes[0]?.sentence_id } });
    say("Note saved");
  }, { class: "quiet small" });
  if (a.text) {
    return h("div", {}, h("div", { class: "answer" }, h("p", { class: "written" }, a.text), h("ul", { class: "quotes" }, a.quotes.map((q) => h("li", {}, h("mark", { class: "paper-words", onclick: () => openSentence(q.sentence_id) }, q.text), " ", sourceChip(q, names[q.paper_id])))),
      h("p", { class: "small" }, `Written by ${a.made_by} from the passages below. Each quotation was checked against the paper.`), save), h("details", {}, h("summary", {}, "Show the passages it read"), passages));
  }
  return h("div", {}, a.notice && h("p", { class: "warn" }, a.notice), h("div", { class: "row between" }, h("h2", {}, "Best passages in your papers"), save), h("p", { class: "small" }, "The sentences that answer most directly are highlighted."), passages);
}

// ---------------------------------------------------------------- compare

function picker(papers, ids, base, word) {
  const picked = new Set(ids);
  const go = h("button", { type: "button", onclick: () => { location.hash = `#/${base}/${[...picked]}`; } }, word);
  const check = () => { go.disabled = picked.size < 2 || picked.size > 5; };
  check();
  return h("div", { class: "picker" }, h("p", {}, "Choose two to five papers."), h("ul", { class: "papers" }, papers.filter((p) => p.status === "ready").map((p) => h("li", {},
    h("input", { type: "checkbox", id: `pick-${p.id}`, checked: picked.has(p.id), onchange: (event) => { event.target.checked ? picked.add(p.id) : picked.delete(p.id); check(); } }),
    h("label", { htmlFor: `pick-${p.id}` }, h("span", { class: "paper-words" }, p.title), h("small", {}, p.name))))), go);
}

export async function compare(ids) {
  const [{ papers }, saved] = await Promise.all([api("/papers"), api("/comparisons")]);
  if (!papers.length) return show(emptyLibrary(() => compare(ids)));
  if (ids.length < 2) {
    return show(h("h1", {}, "Compare"), saved.length > 0 && h("section", {}, h("h2", {}, "Saved comparisons"), h("ul", { class: "plain" }, saved.map((c) => h("li", { class: "row between" }, h("a", { href: `#/compare/${c.papers}` }, c.name),
      button("Delete", async () => { await api(`/comparisons/${c.id}`, { method: "DELETE" }); await compare(ids); }, { class: "link" }))))), picker(papers, ids, "compare", "Compare these papers"));
  }
  const table = await api("/compare", { method: "POST", body: { papers: ids } });
  const written = h("div");
  const me = await api("/me");
  show(h("div", { class: "head" }, h("h1", {}, `Comparing ${plural(table.papers.length, "paper")}`), h("div", { class: "row" },
      button("Save", () => dialog("Save this comparison", field("Name", { name: "name", required: true, maxLength: 120, value: "" }), async (form) => { await api("/comparisons", { method: "POST", body: { papers: ids, name: form.get("name") } }); say("Comparison saved"); }), { class: "quiet" }),
      h("a", { class: "button quiet", href: `/api/compare.csv?papers=${ids}` }, "Download CSV"), h("a", { class: "button quiet", href: `#/gaps/${ids}` }, "Find gaps"), h("a", { class: "button quiet", href: "#/compare" }, "Change papers"),
      me.language_model && button("Describe in words", async () => {
        const d = await api("/compare/describe", { method: "POST", body: { papers: ids } });
        fill(written, h("div", { class: "answer" }, h("h2", {}, "In words"), h("h3", {}, "Similar"), h("ul", {}, d.similarities.map((x) => h("li", {}, x))), h("h3", {}, "Different"), h("ul", {}, d.differences.map((x) => h("li", {}, x))), h("p", { class: "small" }, `Written by ${me.language_model.name} from the table. Check it before you use it.`)));
      }, { class: "quiet" }))),
    h("ul", { class: "observations" }, table.observations.map((o) => h("li", { class: o.kind }, o.text))), written,
    h("div", { class: "table-wrap", tabIndex: 0 }, h("table", {}, h("thead", {}, h("tr", {}, h("td", {}), table.papers.map((p) => h("th", { scope: "col" }, h("a", { href: `#/papers/${p.id}` }, p.name), h("small", {}, p.title))))),
      h("tbody", {}, table.fields.map((name) => h("tr", {}, h("th", { scope: "row" }, name), table.papers.map((p) => cell(p.cells[name]))))))));
}

function cell(c) {
  if (!c || !c.value || c.status === "rejected") return h("td", { class: "missing" }, "Not stated");
  const text = h("div", { class: "cell-text paper-words" }, c.value);
  const more = c.value.length > 230 && h("button", { type: "button", class: "link small", onclick: (event) => { event.target.textContent = text.classList.toggle("open") ? "Show less" : "Show all"; } }, "Show all");
  return h("td", {}, text, more, h("div", { class: "cell-foot" }, sourceChips(c.sources), ["verified", "edited"].includes(c.status) && h("span", { class: `state ${c.status}` }, c.status === "verified" ? "Checked" : "Edited by you")));
}

// ---------------------------------------------------------------- gaps

export async function gaps(ids) {
  const [{ papers }, kept] = await Promise.all([api("/papers"), api("/gaps")]);
  if (!papers.length) return show(emptyLibrary(() => gaps(ids)));
  const keptList = () => kept.length > 0 && h("section", {}, h("h2", {}, "Gaps you kept"), h("ul", { class: "plain" }, kept.map((g) => h("li", {}, h("p", {}, g.text, " ", sourceChips(g.sources)),
    button("Delete", async () => { await api(`/gaps/${g.id}`, { method: "DELETE" }); await gaps(ids); }, { class: "link" })))));
  if (ids.length < 2) return show(h("h1", {}, "Research gaps"), h("p", { class: "lead" }, "The app collects what the authors say is missing, and groups it by theme."), keptList(), picker(papers, ids, "gaps", "Find gaps in these papers"));
  const found = await api("/gaps/find", { method: "POST", body: { papers: ids } });
  show(h("div", { class: "head" }, h("h1", {}, "Candidate gaps"), h("a", { class: "button quiet", href: "#/gaps" }, "Change papers")),
    h("p", { class: "careful-box" }, `These are gaps within ${plural(found.papers.length, "paper")} only. Someone may already have filled them, so search the wider literature before you choose one.`),
    found.gaps.length ? h("div", { class: "gaps" }, found.gaps.map((g) => gapCard(g, ids, found.papers.length))) : h("p", {}, "These papers state no limitation or future work that the app could group."),
    found.matrix.rows.length > 0 && found.matrix.datasets.length > 0 && matrix(found.matrix));
}

function gapCard(g, ids, total) {
  if (!g.text) {
    return h("article", { class: "gap" }, h("h2", {}, g.theme), h("ul", { class: "quotes" }, g.evidence.map((s) => h("li", {}, h("span", { class: "paper-words" }, s.text), " ", sourceChip(s, s.paper)))));
  }
  const area = h("textarea", { rows: 1, value: g.text, "aria-label": "Candidate gap" });
  const card = h("article", { class: "gap" }, h("div", { class: "row between" }, h("h2", {}, g.theme), h("span", { class: "small" }, `${g.papers.length} of ${total} papers`)), area,
    h("ul", { class: "quotes" }, g.evidence.map((s) => h("li", {}, h("span", { class: "paper-words" }, s.text), " ", sourceChip(s, s.paper)))),
    h("div", { class: "row" }, button("Keep this gap", async () => { await api("/gaps", { method: "POST", body: { text: area.value, papers: ids, evidence: g.evidence.map((s) => s.sentence_id) } }); say("Gap kept"); card.classList.add("kept"); }, { class: "small" }),
      button("Dismiss", () => card.remove(), { class: "quiet small" })));
  return card;
}

const matrix = (m) => h("section", {}, h("h2", {}, "Which technique was used with which dataset"), h("p", { class: "small" }, "An empty square means none of these papers reports that combination."),
  h("div", { class: "table-wrap", tabIndex: 0 }, h("table", { class: "matrix" }, h("thead", {}, h("tr", {}, h("td", {}), m.datasets.map((d) => h("th", { scope: "col" }, d)))),
    h("tbody", {}, m.rows.map((r) => h("tr", {}, h("th", { scope: "row" }, r.technique), r.papers.map((names) => h("td", { class: names.length ? "used" : "" }, names.join(", ")))))))));

// ---------------------------------------------------------------- notes

function noteList(notes, again) {
  if (!notes.length) return h("p", { class: "small" }, "No notes yet.");
  return h("ul", { class: "notes" }, notes.map((n) => {
    const item = h("li", {});
    const related = h("div");
    const view = () => fill(item, n.source && h("blockquote", { class: "paper-words" }, n.source.text), h("p", { class: "note-text" }, n.text),
      h("div", { class: "row" }, n.source ? sourceChip(n.source, n.paper) : n.paper && h("a", { href: `#/papers/${n.paper_id}`, class: "small" }, n.paper),
        button("Edit", edit, { class: "link" }), button("Related notes", async () => {
          const close = await api(`/notes/${n.id}/related`);
          fill(related, close.length ? h("ul", { class: "related" }, close.map((r) => h("li", {}, r.text, r.paper && h("small", {}, ` ${r.paper}`)))) : h("p", { class: "small" }, "No other note is about something similar."));
        }, { class: "link" }), button("Delete", async () => { await api(`/notes/${n.id}`, { method: "DELETE" }); await again(); }, { class: "link" })), related);
    const edit = () => {
      const area = h("textarea", { rows: 4, value: n.text, "aria-label": "Note" });
      fill(item, area, h("div", { class: "row" }, button("Save", async () => { await api(`/notes/${n.id}`, { method: "PATCH", body: { text: area.value } }); await again(); }, { class: "small" }), button("Cancel", view, { class: "quiet small" })));
    };
    view();
    return item;
  }));
}

export async function notes() {
  const all = await api("/notes");
  const area = h("textarea", { rows: 3, placeholder: "Write a note", "aria-label": "New note" });
  show(h("h1", {}, "Notes"), area, h("div", { class: "row" }, button("Save note", async () => { if (area.value.trim()) { await api("/notes", { method: "POST", body: { text: area.value } }); await notes(); } }, { class: "small" })), noteList(all, notes));
}
