# Security

Headframe runs on your own machine, and a tool made from it holds private data in its workspace. A flaw here can expose that, and is copied into every project made from the template, so please report one privately.

## Reporting a problem

Use [GitHub's private advisory form](https://github.com/3DTHNeal/headframe/security/advisories/new), not a public issue. Say what you ran, what happened and what an attacker gains. Leave your own data out: the fictional workspace in `example/` can show almost anything.

This is a personal project, so there's no bounty. Only the latest `main` is supported.

## What counts

- The dashboard letting a web page, or another user on the machine, read data or trigger an action.
- Text from outside getting a Claude run past its limits, such as editing a file it wasn't given.
- A way past `tools/check_public.py` for the kinds of data it says it catches.

## What doesn't

- Anything that needs your user account on the machine already. Whoever has it can read the workspace directly.
- A flaw in a dependency with no path through Headframe. Report that upstream.
