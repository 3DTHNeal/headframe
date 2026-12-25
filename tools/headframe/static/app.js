// The shell: the tab bar, the one way a tab asks the server for anything, and a safe way to build elements.
// A tab is a script in static/tabs/ that calls Shell.tab(id, render). render(main, shell) fills the page; nothing here
// ever sets innerHTML, so text from the workspace or from outside is shown as text and never read as markup.
"use strict";

const Shell = (() => {
  const renders = new Map();
  let tabs = [];

  function tab(id, render) {
    renders.set(id, render);
  }

  // Build an element: el("p", {class: "muted"}, "text", child). Attributes that start with "on" take a function.
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (name.startsWith("on") && typeof value === "function") node.addEventListener(name.slice(2), value);
      else node.setAttribute(name, value === true ? "" : String(value));
    }
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  // Replace a node's children: arrays are flattened, and null, undefined and false left out, as el() does.
  function fill(node, ...children) {
    node.replaceChildren(...children.flat(Infinity).filter(c => c !== null && c !== undefined && c !== false)
      .map(c => c instanceof Node ? c : document.createTextNode(String(c))));
    return node;
  }

  // Ask the server. GET without a body, POST with one. Resolves to the JSON answer, or rejects with an Error whose
  // message is the server's, ready to show.
  async function api(path, body) {
    const init = body === undefined ? {} :
      {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
    let answer;
    try {
      answer = await fetch(path, init);
    } catch (err) {
      throw new Error("The dashboard isn't answering. Is it still running?");
    }
    let data = {};
    try { data = await answer.json(); } catch (err) { data = {}; }
    if (!answer.ok) {
      const problem = new Error(data.error || `The server said ${answer.status}.`);
      problem.keyNeeded = Boolean(data.key_needed);
      throw problem;
    }
    return data;
  }

  let noticeTimer = 0;
  function notice(text, seconds = 6) {
    const box = document.getElementById("notice");
    box.textContent = text;
    box.hidden = false;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => { box.hidden = true; }, seconds * 1000);
  }

  function failed(main, err) {
    main.replaceChildren(el("p", {class: "error"}, err.message || String(err)));
  }

  async function show(id) {
    const main = document.getElementById("main");
    for (const button of document.querySelectorAll("#tabs button")) {
      if (button.dataset.tab === id) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
    const render = renders.get(id);
    if (!render) {
      main.replaceChildren(el("p", {class: "error"}, `The ${id} tab has no script.`));
      return;
    }
    main.replaceChildren(el("p", {class: "muted"}, "Loading…"));
    try {
      await render(main, Shell);
    } catch (err) {
      failed(main, err);
    }
    main.focus();
  }

  async function start() {
    const main = document.getElementById("main");
    let shell;
    try {
      shell = await api("/api/shell");
    } catch (err) {
      failed(main, err);
      return;
    }
    tabs = shell.tabs;
    const nav = document.getElementById("tabs");
    nav.replaceChildren(...tabs.map(t => el("button", {
      type: "button", class: "sp-btn is-ghost", "data-tab": t.id,
      onclick: () => { location.hash = t.id; },
    }, t.title)));
    const chosen = () => {
      const wanted = location.hash.slice(1);
      return tabs.some(t => t.id === wanted) ? wanted : (tabs[0] || {}).id;
    };
    window.addEventListener("hashchange", () => show(chosen()));
    if (tabs.length) show(chosen());
    else main.replaceChildren(el("p", {class: "muted"}, "No tabs are registered."));
  }

  document.addEventListener("DOMContentLoaded", start);
  return {tab, el, fill, api, notice, show};
})();
