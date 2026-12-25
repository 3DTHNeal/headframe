// Guide: the pages in docs/, drawn from their Markdown as elements and text, never as HTML, so a page can't run
// anything. Enough Markdown for a guide: headings, paragraphs, lists, tables, code blocks, inline code, bold, italic and
// links. A link to another page of the guide opens it here; one to the web opens in a new tab.
"use strict";

Shell.tab("guide", async (main, shell) => {
  const {el, fill, api, notice} = shell;
  const index = await api("/api/guide");

  function inline(text) {
    const parts = [];
    const pattern = /`([^`]+)`|\*\*([^*]+)\*\*|\*([^*]+)\*|\[([^\]]+)\]\(([^)\s]+)\)/g;
    let at = 0, found;
    while ((found = pattern.exec(text))) {
      if (found.index > at) parts.push(text.slice(at, found.index));
      if (found[1] !== undefined) parts.push(el("code", {}, found[1]));
      else if (found[2] !== undefined) parts.push(el("strong", {}, ...inline(found[2])));
      else if (found[3] !== undefined) parts.push(el("em", {}, ...inline(found[3])));
      else parts.push(link(found[4], found[5]));
      at = pattern.lastIndex;
    }
    if (at < text.length) parts.push(text.slice(at));
    return parts;
  }

  function link(label, target) {
    const page = /^([a-z0-9-]+|README)\.md(#.*)?$/.exec(target);
    if (page) return el("a", {href: "#guide", onclick: event => { event.preventDefault(); open(page[1]); }}, ...inline(label));
    if (/^https:\/\//.test(target)) return el("a", {href: target, target: "_blank", rel: "noopener noreferrer"}, ...inline(label));
    return el("span", {}, ...inline(label));
  }

  function cells(line) {
    return line.trim().replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());
  }

  function render(text) {
    const out = [];
    const lines = text.replace(/\r\n/g, "\n").split("\n");
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      const fence = /^(`{3,})/.exec(line);
      if (fence) {
        const code = [];
        i++;
        while (i < lines.length && !lines[i].startsWith(fence[1])) code.push(lines[i++]);
        i++;
        out.push(el("pre", {}, el("code", {}, code.join("\n"))));
        continue;
      }
      const heading = /^(#{1,4})\s+(.*)$/.exec(line);
      if (heading) {
        out.push(el(`h${Math.min(heading[1].length + 1, 4)}`, {}, ...inline(heading[2])));
        i++;
        continue;
      }
      if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
        const head = cells(line);
        const rows = [];
        i += 2;
        while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(cells(lines[i++]));
        out.push(el("table", {}, el("thead", {}, el("tr", {}, head.map(h => el("th", {}, ...inline(h))))),
          el("tbody", {}, rows.map(r => el("tr", {}, r.map(c => el("td", {}, ...inline(c))))))));
        continue;
      }
      const item = /^\s*([-*]|\d+\.)\s+(.*)$/.exec(line);
      if (item) {
        const ordered = /\d/.test(item[1]);
        const items = [];
        while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
          items.push(el("li", {}, ...inline(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ""))));
          i++;
        }
        out.push(el(ordered ? "ol" : "ul", {}, items));
        continue;
      }
      if (!line.trim()) { i++; continue; }
      const paragraph = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|`{3}|\s*([-*]|\d+\.)\s|\s*\|)/.test(lines[i])) paragraph.push(lines[i++]);
      out.push(el("p", {}, ...inline(paragraph.join(" "))));
    }
    return out;
  }

  async function open(name) {
    try {
      const page = await api(`/api/guide/page?name=${encodeURIComponent(name)}`);
      draw(page);
    } catch (err) { notice(err.message, 12); }
  }

  function draw(page) {
    const nav = el("ul", {}, index.pages.map(p => el("li", {},
      p.name === page.name ? el("strong", {}, p.title) : link(p.title, `${p.name}.md`))));
    const about = el("p", {class: "muted"}, `Version ${index.version}` + (index.commit ? `, commit ${index.commit}` : "") + ".");
    fill(main, el("div", {class: "card"}, el("p", {class: "sp-label"}, "Pages"), nav, about), ...render(page.text));
  }

  if (!index.pages.length) {
    fill(main, el("h1", {}, "Guide"), el("p", {class: "muted"}, "There's no docs/ folder in the code folder."));
    return;
  }
  await open(index.pages[0].name);
});
