// Small helpers that every screen uses.

/** Build a piece of the page: h("p", {class: "small"}, "Hello"). Text is always inserted as text, never as HTML. */
export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2).toLowerCase(), value);
    else if (name in element && name !== "list" && name !== "form") element[name === "class" ? "className" : name] = value;
    else element.setAttribute(name === "class" ? "class" : name, value === true ? "" : value);
  }
  return fill(element, children);
}

/** Replace what is inside an element. Empty values are skipped, so screens can write: ready && button(...) */
export function fill(element, ...children) {
  element.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
  return element;
}

/** Talk to the server. Errors come back as sentences that can be shown to the user. */
export async function api(path, { method = "GET", body } = {}) {
  const options = { method, headers: { "X-Workspace": "1" } };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let reply;
  try {
    reply = await fetch("/api" + path, options);
  } catch {
    throw new Error("The app is not answering. Check that its terminal window is still open.");
  }
  if (reply.status === 401 && location.hash !== "#/sign-in") {
    location.hash = "#/sign-in";
    throw new Error("Sign in first.");
  }
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) {
    const detail = Array.isArray(data.detail) ? "Check what you typed: " + data.detail.map((d) => d.msg).join(", ") : data.detail;
    throw new Error(detail || "Something went wrong. Try again.");
  }
  return data;
}

export function say(text, isProblem = false) {
  const box = h("div", { class: isProblem ? "message problem" : "message" }, text);
  document.getElementById("messages").append(box);
  setTimeout(() => box.remove(), isProblem ? 7000 : 3500);
}

/** Run something when a button is pressed, keep the button from being pressed twice, and show any problem. */
export function button(label, action, props = {}) {
  const element = h("button", { type: "button", ...props }, label);
  element.addEventListener("click", async (event) => {
    element.disabled = true;
    try {
      await action(event);
    } catch (problem) {
      say(problem.message, true);
    } finally {
      element.disabled = false;
    }
  });
  return element;
}

/** Show a new screen. */
export function show(...children) {
  fill(document.getElementById("main"), children);
}

export const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

export async function copy(text, what) {
  try {
    await navigator.clipboard.writeText(text);
    say(`${what} copied`);
  } catch {
    say("The browser did not allow copying. Select the text and copy it by hand.", true);
  }
}

/** A small window on top of the page, for forms such as "Edit details". */
export function dialog(title, content, onSave, saveLabel = "Save") {
  const box = h("dialog", { class: "dialog", "aria-label": title });
  const form = h("form", { method: "dialog" }, h("h2", {}, title), content,
    h("div", { class: "row end" }, button("Cancel", () => box.close(), { class: "quiet" }), onSave && h("button", { type: "submit" }, saveLabel)));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await onSave(new FormData(form));
      box.close();
    } catch (problem) {
      say(problem.message, true);
    }
  });
  box.append(form);
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
  return box;
}

export function field(label, props = {}, hint = "") {
  const input = props.rows ? h("textarea", props) : h("input", { type: "text", ...props });
  return h("label", { class: "field" }, h("span", {}, label), input, hint && h("small", {}, hint));
}
