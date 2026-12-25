// Settings: a form for each section, what's wrong with the file, and its history with Put back.
"use strict";

Shell.tab("settings", async (main, shell) => {
  const {el, fill, api, notice} = shell;
  let view = await api("/api/settings");

  function input(field) {
    const id = `setting-${field.path}`;
    let control;
    if (field.input === "checkbox") {
      control = el("input", {id, type: "checkbox", checked: field.value === true});
    } else if (field.input === "list") {
      control = el("textarea", {id, rows: 3}, (field.value || []).join("\n"));
      control.style.minHeight = "4rem";
    } else {
      control = el("input", {id, type: field.input === "number" ? "number" : field.input === "date" ? "date" : "text",
        value: field.value === null || field.value === undefined ? "" : String(field.value)});
    }
    control.dataset.path = field.path;
    control.dataset.was = control.type === "checkbox" ? String(control.checked) : control.value;
    return el("div", {class: "card"}, el("label", {for: id}, el("strong", {}, field.label)), el("div", {}, control),
      field.help ? el("p", {class: "muted"}, field.help) : null);
  }

  async function save(form) {
    const changes = {};
    for (const control of form.querySelectorAll("[data-path]")) {
      const now = control.type === "checkbox" ? String(control.checked) : control.value;
      if (now === control.dataset.was) continue;
      changes[control.dataset.path] = control.type === "checkbox" ? control.checked
        : control.type === "number" && now !== "" ? Number(now) : now;
    }
    if (!Object.keys(changes).length) { notice("Nothing changed."); return; }
    try {
      view = await api("/api/settings", {changes, based_on: view.version});
      notice("Saved.");
      draw();
    } catch (err) { notice(err.message, 12); }
  }

  async function putBack(stamp) {
    try {
      view = await api("/api/settings/put-back", {stamp, based_on: view.version});
      notice("Put back. That's in the history too, so it can be undone.");
      draw();
    } catch (err) { notice(err.message, 12); }
  }

  function draw() {
    const problems = [...view.errors.map(e => el("li", {class: "error"}, e)), ...view.warnings.map(w => el("li", {class: "warn"}, w))];
    const forms = view.sections.map(section => {
      const form = el("form", {onsubmit: event => { event.preventDefault(); save(form); }},
        section.about ? el("p", {class: "muted"}, section.about) : null,
        section.fields.map(input),
        el("button", {type: "submit", class: "sp-btn is-primary", disabled: view.example}, `Save ${section.title}`));
      return [el("h2", {class: "sp-label"}, section.title), form];
    });
    const past = view.history.map(entry => el("tr", {},
      el("td", {}, new Date(entry.at).toLocaleString()), el("td", {}, entry.file), el("td", {}, entry.reason),
      el("td", {}, entry.kept ? el("button", {type: "button", class: "sp-btn", disabled: view.example,
        onclick: () => putBack(entry.stamp)}, "Put back") : "")));
    fill(main,
      el("h1", {}, "Settings"),
      view.example ? el("p", {class: "muted"}, "This is the example, so its settings are shown but can't be changed.") : null,
      problems.length ? el("ul", {}, problems) : null,
      forms,
      el("h2", {class: "sp-label"}, "History"),
      past.length ? el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "When"), el("th", {}, "File"),
        el("th", {}, "Why"), el("th", {}, ""))), el("tbody", {}, past)) : el("p", {class: "muted"}, "No changes yet."));
  }

  draw();
});
