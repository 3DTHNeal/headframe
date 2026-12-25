// Workspace: where the data is, making your own, its backups, and updating the code.
"use strict";

Shell.tab("workspace", async (main, shell) => {
  const {el, fill, api, notice} = shell;

  async function act(path, body, done) {
    try {
      const answer = await api(path, body);
      if (answer.restarting) {
        notice("Restarting. The page reloads once the dashboard is back.", 30);
        setTimeout(() => location.reload(), 4000);
        return;
      }
      if (done) notice(done(answer));
      draw(answer.workspace !== undefined ? answer : await api("/api/workspace"));
    } catch (err) {
      notice(err.message, 12);
    }
  }

  function setup(view) {
    const folder = el("input", {type: "text", value: view.suggested, size: 50, "aria-label": "Folder"});
    const name = el("input", {type: "text", placeholder: "Its name (optional)", "aria-label": "Name"});
    return el("div", {class: "card"},
      el("p", {}, `This is the example that ships with ${view.name}. Make a workspace of your own: a folder outside the code, where everything of yours is kept.`),
      el("div", {class: "row"}, folder, name,
        el("button", {type: "button", class: "sp-btn is-primary",
          onclick: () => act("/api/workspace/setup", {folder: folder.value, name: name.value})}, "Make it")));
  }

  function checks(found) {
    return el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, "Check"), el("th", {}, "State"), el("th", {}, "Detail"))),
      el("tbody", {}, found.map(f => el("tr", {},
        el("td", {}, f.label),
        el("td", {class: f.state === "ok" ? "good" : f.state === "warn" ? "warn" : "error"}, f.state),
        el("td", {}, f.detail, f.fix ? el("div", {class: "muted"}, f.fix) : null)))));
  }

  function backups(about) {
    if (about.example) return el("p", {class: "muted"}, "The example has nothing of yours to back up.");
    const rows = about.copies.map(copy => el("tr", {},
      el("td", {}, new Date(copy.at).toLocaleString()),
      el("td", {}, copy.kind || "yours"),
      el("td", {}, `${Math.max(1, Math.round(copy.bytes / 1024))} KB`),
      el("td", {}, el("button", {type: "button", class: "sp-btn",
        onclick: () => act("/api/backup/restore", {name: copy.name},
          a => `Put back ${a.restored.restored}.` + (a.restored.saved_first ? ` What it replaced is kept as ${a.restored.saved_first.name}.` : ""))},
        "Put back"))));
    return el("div", {},
      el("p", {class: about.fresh ? "muted" : "warn"}, about.copies.length
        ? (about.fresh ? `${about.copies.length} copies kept.` : `No copy in the last ${about.fresh_days} days.`)
        : "No copies yet."),
      el("div", {class: "row"}, el("button", {type: "button", class: "sp-btn", disabled: !about.database,
        onclick: () => act("/api/backup", {}, a => `Made ${a.made.name}.`)}, "Back up now")),
      rows.length ? el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Made"), el("th", {}, "By"),
        el("th", {}, "Size"), el("th", {}, ""))), el("tbody", {}, rows)) : null);
  }

  let latest = null;

  function updates(view) {
    const u = latest;
    const parts = [];
    if (view.moved) {
      parts.push(el("p", {}, `The code moved from ${view.moved.from} to ${view.moved.to} since the dashboard started.`),
        el("button", {type: "button", class: "sp-btn is-primary", onclick: () => act("/api/restart", {})}, "Restart on it"));
    }
    if (!u) parts.push(el("p", {class: "muted"}, "Checking GitHub for updates…"));
    else if (u.error) parts.push(el("p", {class: "muted"}, u.error));
    else if (!u.available) parts.push(el("p", {class: "muted"}, `Up to date at ${u.current}.`));
    else {
      parts.push(el("p", {}, `${u.behind} new commit${u.behind === 1 ? "" : "s"} on GitHub's main.`),
        el("ul", {}, (u.changes || []).slice(0, 20).map(c => el("li", {}, c))));
      if (u.why_not) parts.push(el("p", {class: "warn"}, u.why_not));
      else parts.push(el("button", {type: "button", class: "sp-btn is-primary",
        onclick: () => act("/api/update", {switch: Boolean(u.switch)})}, u.switch ? "Switch to main and update" : "Update"));
    }
    return el("div", {class: "card"}, parts);
  }

  let current = null;

  function draw(view) {
    current = view;
    fill(main,
      el("h1", {}, "Workspace"),
      view.example ? setup(view) : el("div", {class: "card"}, el("code", {}, view.workspace),
        el("p", {class: "muted"}, `Named by ${view.origin}.`)),
      el("h2", {class: "sp-label"}, "Checks"), checks(view.doctor),
      el("h2", {class: "sp-label"}, "Backups"), el("div", {class: "card"}, backups(view.backup)),
      el("h2", {class: "sp-label"}, "Code"), updates(view));
  }

  draw(await api("/api/workspace"));
  try {
    latest = await api("/api/workspace/updates");
  } catch (err) {
    latest = {available: false, error: err.message};
  }
  if (location.hash === "#workspace") draw(current);
});
