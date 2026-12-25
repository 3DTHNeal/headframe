// Home: what the dashboard runs on. The tab every project replaces with its own first page.
"use strict";

Shell.tab("home", async (main, {el, fill, api}) => {
  const about = await api("/api/home");
  fill(main,
    el("h1", {}, about.name),
    el("p", {class: "sp-label"}, "Workspace"),
    el("div", {class: "card"},
      el("p", {}, el("code", {}, about.workspace)),
      el("p", {class: "muted"}, about.example
        ? `This is the example that ships with ${about.name}. Make one of your own with \`${about.slug} init <folder> --use\`.`
        : `Named by ${about.origin}.`)),
    el("p", {class: "sp-label"}, "Version"),
    el("div", {class: "card"}, el("p", {}, about.version)),
  );
});
