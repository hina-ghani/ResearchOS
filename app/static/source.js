// The right-hand pane: the real page of the paper, with the quoted sentence highlighted.
import { api, button, field, dialog, h, say } from "./ui.js";

const pane = document.getElementById("source");
let current = null;

/** The yellow label that stands behind every value, answer and table cell. Pressing it opens the source. */
export function sourceChip(source, name = "") {
  return h("button", { type: "button", class: "chip", title: "Show this in the paper", onclick: () => openSentence(source.sentence_id) },
    name ? `${name}, p. ${source.page}` : `p. ${source.page}`);
}

/** One chip per page, so three sentences on one page do not make three chips. */
export function sourceChips(sources, name = "") {
  const pages = new Map(sources.map((s) => [s.page, s]).reverse());
  return [...pages.values()].reverse().map((s) => sourceChip(s, name));
}

export async function openSentence(id) {
  try {
    const s = await api(`/sentences/${id}`);
    showPage({ ...s, boxes: s.boxes });
  } catch (problem) {
    say(problem.message, true);
  }
}

export function openPage(paper, page = 1) {
  showPage({ paper_id: paper.id, title: paper.title, name: paper.name, pages: paper.pages, page, boxes: [], sentence_id: null });
}

export function closeSource() {
  pane.hidden = true;
  current = null;
  document.body.classList.remove("with-source");
}

function showPage(view) {
  current = view;
  const boxes = view.boxes.filter((b) => b[0] === view.page);
  const sheet = h("div", { class: "sheet" });
  const image = h("img", { alt: `Page ${view.page} of ${view.title}` });
  image.addEventListener("load", () => {
    if (current !== view) return;
    boxes.forEach(([, left, top, right, bottom], i) => {
      const mark = h("div", { class: "mark" });
      mark.style.left = `${left * 100 - 0.25}%`;
      mark.style.top = `${top * 100 - 0.15}%`;
      mark.style.width = `${(right - left) * 100 + 0.5}%`;
      mark.style.height = `${(bottom - top) * 100 + 0.3}%`;
      mark.style.animationDelay = `${i * 90}ms`;
      sheet.append(mark);
    });
    const scroller = pane.querySelector(".pages");
    if (boxes.length) scroller.scrollTop = Math.max(0, boxes[0][2] * sheet.clientHeight - scroller.clientHeight * 0.35);
  });
  image.src = `/api/papers/${view.paper_id}/pages/${view.page}.png`;
  sheet.append(image);

  const go = (page) => () => showPage({ ...view, page });
  pane.replaceChildren(
    h("div", { class: "source-head" },
      h("a", { href: `#/papers/${view.paper_id}`, class: "source-title", title: view.title }, view.name),
      h("div", { class: "pager" },
        h("button", { type: "button", class: "quiet small", disabled: view.page <= 1, onclick: go(view.page - 1), "aria-label": "Previous page" }, "‹"),
        h("span", {}, `Page ${view.page} of ${view.pages}`),
        h("button", { type: "button", class: "quiet small", disabled: view.page >= view.pages, onclick: go(view.page + 1), "aria-label": "Next page" }, "›")),
      view.sentence_id && button("Add note", () => noteOn(view), { class: "quiet small" }),
      h("button", { type: "button", class: "quiet small", onclick: closeSource, "aria-label": "Close the source page" }, "✕")),
    h("div", { class: "pages", tabIndex: 0 }, sheet));
  pane.hidden = false;
  document.body.classList.add("with-source");
}

function noteOn(view) {
  dialog("Add a note", [h("blockquote", { class: "paper-words" }, view.text), field("Your note", { name: "text", rows: 4, required: true })],
    async (form) => {
      await api("/notes", { method: "POST", body: { text: form.get("text"), sentence_id: view.sentence_id } });
      say("Note saved");
    });
}
