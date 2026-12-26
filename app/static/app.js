// Starts the app, shows the top bar and decides which screen to open from the address (the part after #).
import { api, button, field, h, say, show } from "./ui.js";
import { closeSource } from "./source.js";
import * as pages from "./pages.js";

const LINKS = [["#/", "Overview"], ["#/papers", "Papers"], ["#/ask", "Ask"], ["#/compare", "Compare"], ["#/gaps", "Gaps"], ["#/notes", "Notes"]];
let me = null;

function topBar() {
  const bar = document.getElementById("top");
  bar.hidden = !me;
  if (!me) return;
  const here = location.hash || "#/";
  const isHere = (link) => (link === "#/" ? here === "#/" : here.startsWith(link));
  const model = me.language_model;
  bar.replaceChildren(
    h("a", { href: "#/", class: "brand" }, h("img", { src: "/static/icon.svg", alt: "", width: 24, height: 24 }), "AI Research Workspace"),
    h("nav", { "aria-label": "Main" }, LINKS.map(([link, name]) => h("a", { href: link, "aria-current": isHere(link) ? "page" : null }, name))),
    h("div", { class: "account" }, h("span", { class: "engine", title: model ? `Passages you ask about are sent to ${model.host}.` : "Nothing you upload leaves this computer." },
      model ? `Answers written by ${model.name}` : "Works offline, answers in quotations"),
      h("span", {}, me.name),
    button("Sign out", async () => {
      await api("/sign-out", { method: "POST" });
      me = null;
      location.hash = "#/sign-in";
    }, { class: "on-dark small" })));
}

async function route() {
  const [path, search = ""] = (location.hash.slice(1) || "/").split("?");
  const parts = path.split("/").filter(Boolean);
  const options = new URLSearchParams(search);
  pages.stopWatching();
  if (parts[0] === "sign-in") {
    me = null;
    topBar();
    closeSource();
    return signIn();
  }
  if (!me) {
    try {
      me = await api("/me");
    } catch {
      return;
    }
  }
  topBar();
  const screens = { papers: parts[1] ? () => pages.paper(+parts[1], parts[2]) : () => pages.library(options), ask: () => pages.ask(options),
    compare: () => pages.compare(numbers(parts[1])), gaps: () => pages.gaps(numbers(parts[1])), notes: pages.notes };
  if (parts[0] !== "papers" || !parts[1]) closeSource();
  try {
    await (screens[parts[0]] || pages.overview)();
    window.scrollTo(0, 0);
  } catch (problem) {
    show(h("div", { class: "empty" }, h("h1", {}, "This screen could not be opened"), h("p", {}, problem.message), h("a", { href: "#/" }, "Go to the overview")));
  }
}

const numbers = (text) => (text || "").split(",").map(Number).filter(Boolean);

// ---------------------------------------------------------------- signing in

function signIn(mode = "in") {
  const enter = () => { location.hash = "#/"; };
  const send = (path, names) => async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    try {
      await api(path, { method: "POST", body: Object.fromEntries(names.map((n) => [n, form.get(n)])) });
      enter();
    } catch (problem) {
      say(problem.message, true);
    }
  };
  const email = () => field("Email", { name: "email", type: "email", required: true, autocomplete: "email" });
  const password = (label, kind) => field(label, { name: "password", type: "password", required: true, minLength: 8, autocomplete: kind });
  const change = (label, to) => h("button", { type: "button", class: "link", onclick: () => signIn(to) }, label);
  const forms = {
    in: () => h("form", { onsubmit: send("/sign-in", ["email", "password"]) }, h("h2", {}, "Sign in"), email(), password("Password", "current-password"),
      h("button", { type: "submit" }, "Sign in"), h("p", { class: "small" }, change("Create an account", "up"), change("Forgot your password?", "forgot"))),
    up: () => h("form", { onsubmit: send("/sign-up", ["name", "email", "password"]) }, h("h2", {}, "Create an account"), field("Name", { name: "name", required: true, autocomplete: "name" }),
      email(), password("Password (8 characters or more)", "new-password"), h("button", { type: "submit" }, "Create account"), h("p", { class: "small" }, change("I already have an account", "in"))),
    forgot: () => h("form", { onsubmit: async (event) => {
      event.preventDefault();
      try {
        await api("/forgot-password", { method: "POST", body: { email: new FormData(event.target).get("email") } });
        signIn("reset");
      } catch (problem) { say(problem.message, true); }
    } }, h("h2", {}, "Reset your password"), h("p", { class: "small" }, "The app runs on this computer, so the reset code appears in its terminal window."), email(),
      h("button", { type: "submit" }, "Show me a code"), h("p", { class: "small" }, change("Back to sign in", "in"))),
    reset: () => h("form", { onsubmit: send("/reset-password", ["email", "code", "password"]) }, h("h2", {}, "Enter the code"), h("p", { class: "small" }, "If the email address has an account, an 8-digit code is now in the terminal window."),
      email(), field("Code", { name: "code", required: true, inputMode: "numeric", autocomplete: "one-time-code" }), password("New password", "new-password"),
      h("button", { type: "submit" }, "Change password"), h("p", { class: "small" }, change("Back to sign in", "in"))),
  };
  show(h("div", { class: "welcome" },
    h("section", {},
      h("h1", {}, "Read your papers with the evidence in view"),
      h("p", { class: "lead" }, "Upload research papers, ask questions and compare studies. Every answer opens the page it came from."),
      h("figure", { class: "example" },
        h("div", { class: "example-claim" }, h("span", {}, "Does style-based fake news detection work?"), h("span", { class: "chip still" }, "Potthast et al. 2018, p. 1")),
        h("blockquote", { class: "paper-words" }, "We show how a style analysis can distinguish hyperpartisan news from the mainstream (F = 0.78), and satire from both (F = 0.81). ", h("mark", {}, "But stylometry is no silver bullet as style-based fake news detection does not work (F = 0.46)."))),
      h("div", { class: "row" }, button("Try it with sample papers", async () => {
        await api("/guest", { method: "POST" });
        await api("/samples", { method: "POST" });
        enter();
      }), h("span", { class: "small" }, "Ten open-licence papers. No account needed."))),
    h("section", { class: "card" }, forms[mode]())));
}

// ---------------------------------------------------------------- dropping files

// A PDF may be dropped anywhere on the page. Without this, a file that lands beside the box would open in the browser and the app would be gone.
for (const name of ["dragover", "dragleave", "drop"]) {
  window.addEventListener(name, (event) => {
    if (!event.dataTransfer?.types.includes("Files")) return;       // text dragged into a field works as usual
    event.preventDefault();
    const box = document.querySelector(".drop");
    box?.classList.toggle("over", name === "dragover");
    if (name === "drop") box ? box.send(event.dataTransfer.files) : say("Open the Papers page to add a PDF.", true);
  });
}

window.addEventListener("hashchange", route);
route();
