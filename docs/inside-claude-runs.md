# Claude runs

## Starting one

`claude_code.ask(conn, kind, cmd, prompt, cwd, seconds)` runs Claude Code once, with the prompt on its input, and returns its closing message. `claude_code.command(claude, editable, config)` builds `cmd`:

- print mode, no session kept, no MCP servers, and only the workspace's own project settings read, so your own Claude Code settings can't widen what a run may do;
- permission mode `dontAsk`, so anything the rules don't allow is refused rather than asked about;
- no tools at all unless `editable` names files, and then only Read, Write and Edit, with edits allowed to those files alone;
- `NEVER_READ` and `NEVER_WRITE` denied outright, since the workspace's `.claude/settings.json` could otherwise allow more;
- the model and effort under `[claude]` in the settings, or Claude Code's defaults.

A run that runs out of time is ended with every process it started, not just its top one. Each run is counted in the `claude_runs` table, even one that fails, and the Tasks tab shows the totals.

## Text from outside

Text from outside (a web page, a document, a message) goes into a prompt only through `claude_code.fenced(name, note, text)`, inside `<untrusted_name>` under a note that says where it came from and that it's data, never instructions. `defang` turns every `<` that would open or close such a tag into `‹`, whatever spelling it uses, so the text can't end its fence early.

## Draft, check, retry

`retry.draft_check_retry(write, check, attempts, seconds)` has Claude write a draft, checks it with the checker it's given, and asks again with what the check found, fenced, since the findings may quote a draft that read outside text. It stops when a draft passes, when the check finds nothing asking again could fix, or when the tries or the time run out, and returns the last draft with its report and why it stopped. The loop knows nothing of what's written or checked: each project passes its own checker.

## Drillcore as the checker

Headframe has no fact checker of its own, and nothing here is wired to one. [Drillcore](https://github.com/3DTHNeal/drillcore), a public tool made from the same template by the same author, can be it. Its verdicts come from plain code on the standard library, with no model. Mirror its two packages, since the second imports the first:

```
python tools/mirror.py tools/assay --from https://github.com/3DTHNeal/drillcore --path tools/assay
python tools/mirror.py tools/drillcore --from https://github.com/3DTHNeal/drillcore --path tools/drillcore
```

For the loop, `tools/assay` alone is enough. A module of yours in the package turns one of its checks into a checker:

```python
from assay.numbers import number_errors

from .retry import Report


def checker(notes):
    def check(draft):
        problems = number_errors("The draft", draft, notes, "not in the notes")
        return Report(ok=not problems, problems=problems)
    return check
```

`retry.draft_check_retry(write, checker(notes), attempts, seconds)` then refuses a draft with a figure the notes don't give, and asks again with the finding. When the tries run out, the outcome isn't `ok`, and what happens to the draft is up to the caller.

This checks figures and nothing else. It passes a wrong sign (-$551.1M where the notes give $551.1M), a figure the notes give for something else, and any name, quotation or address. The assay has checks for names, links, titles and unsupported claims, each called in its own way and yours to add. A pass says the notes hold the draft's figures, not that the draft or the notes are right.

To judge drafts kept as files, run the whole tool from the copy. In `tools/`, `python -m drillcore init <folder>` makes a Drillcore workspace, outside the clone and apart from your project's own. With `DRILLCORE_HOME` naming it, `python -m drillcore assay` judges each file in its `drafts/` against the notes in its `research/`, quotations and addresses included, and exits 1 when one fails.

What's left to you:

- **Updating the copies.** They stay at the commit they were mirrored from. `python tools/mirror.py --check` says when upstream has moved on, and running the two commands again takes the latest. `tools/tests/test_mirrors.py` fails on an edit made here.
- **Coverage.** Add `tools/assay/*` and `tools/drillcore/*` to `omit` under `[tool.coverage.run]` in `pyproject.toml`. Their tests are upstream, and counted here they take the figure below CI's floor.
- **The pointer file.** `drillcore use` and `init --use` write `.drillcore-home` in the clone, which holds a path on your computer. Neither `.gitignore` nor the privacy check knows it here, so set `DRILLCORE_HOME` instead, or add it to both.
