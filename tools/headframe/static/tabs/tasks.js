// Tasks: each kind of background task with its latest run and a button to start one. Polls while one runs.
"use strict";

Shell.tab("tasks", async (main, shell) => {
  const {el, fill, api, notice} = shell;
  let timer = 0;

  async function start(kind) {
    try {
      draw(await api("/api/tasks/start", {kind}));
    } catch (err) { notice(err.message, 12); }
  }

  function state(last) {
    if (!last) return "Never run.";
    if (last.running) return `Running: ${last.detail}`;
    return `${last.ok ? "Done" : "Failed"}: ${last.detail}`;
  }

  function draw(view) {
    clearTimeout(timer);
    const rows = view.kinds.map(k => {
      const last = k.latest;
      return el("div", {class: "card"},
        el("div", {class: "row"}, el("strong", {}, k.label[0].toUpperCase() + k.label.slice(1)),
          el("button", {type: "button", class: "sp-btn", disabled: Boolean(k.refusal), title: k.refusal || "",
            onclick: () => start(k.id)}, "Start")),
        el("p", {class: !last || last.running ? "muted" : last.ok ? "good" : "error"}, state(last)),
        k.refusal && !(last && last.running) ? el("p", {class: "muted"}, k.refusal) : null);
    });
    const week = view.usage.week, all = view.usage.all;
    const cost = "$" + week.cost_usd.toFixed(2);
    fill(main,
      el("h1", {}, "Tasks"),
      rows.length ? rows : el("p", {class: "muted"}, "No kinds of task are registered."),
      el("h2", {class: "sp-label"}, "Claude runs"),
      el("p", {}, `This week: ${week.runs} runs, ${week.minutes} minutes, ${cost}` +
        (week.uncosted ? `, with ${week.uncosted} stopped before a cost was reported.` : ".")),
      el("p", {class: "muted"}, `In all: ${all.runs} runs, ${all.failed} failed.`));
    if (view.kinds.some(k => k.latest && k.latest.running)) {
      timer = setTimeout(async () => {
        if (location.hash && location.hash !== "#tasks") return;
        try { draw(await api("/api/tasks")); } catch (err) { notice(err.message, 12); }
      }, 2000);
    }
  }

  draw(await api("/api/tasks"));
});
