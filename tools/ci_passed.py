#!/usr/bin/env python3
"""Say whether every job in this CI run passed, for the one check to go by, `all-passed` in .github/workflows/ci.yml.

GitHub's own summary, `needs.*.result`, can't be trusted for it: with one macOS cell waiting for a runner that never came,
it read success for a test job whose Windows cells had failed. So this reads every job of this attempt from the API.
A re-run attempt lists the jobs it didn't re-run too, with the results they kept.

A macOS cell GitHub found no runner for is cancelled with no step run. That isn't a failure of what's tested, and isn't a
pass either: it's named as untested, here and in the job's `untested` output. Anything else that didn't pass fails, and so does a job
that ought to be listed and isn't: NEEDS names the jobs this one waits on, and CELLS says how many the test matrix has.
"""
import json
import os
import subprocess
import sys
import time
from typing import Any

# The jobs that wait on this one, or are it.
AFTER = ("all-passed", "report")
# The API can still list a job as running for a few seconds after it finished, so it's asked again, for up to two minutes.
TRIES, WAIT_SECONDS = 12, 10
FIELDS = "{name, status, conclusion, steps: (.steps | length)}"


def listed() -> list[dict[str, Any]]:
    """Every job in this attempt of the run."""
    run = "repos/{GITHUB_REPOSITORY}/actions/runs/{GITHUB_RUN_ID}/attempts/{GITHUB_RUN_ATTEMPT}".format(**os.environ)
    said = subprocess.run(["gh", "api", "--paginate", f"{run}/jobs?per_page=100", "--jq", f".jobs[] | {FIELDS}"],
                          stdout=subprocess.PIPE, encoding="utf-8", check=True).stdout
    return [json.loads(line) for line in said.splitlines()]


def never_ran(job: dict[str, Any]) -> bool:
    """Whether this is a macOS cell no runner took. A job GitHub won't start for want of payment
    has no steps either, but its conclusion is failure."""
    return job["name"].startswith("test (macos-") and job["conclusion"] == "cancelled" and not job["steps"]


def absent(jobs: list[dict[str, Any]]) -> list[str]:
    """The jobs that should have run and didn't, or aren't listed. Only a scheduled run on a main already tested may skip
    its checks, and then it skips every one. A pull request skips `due` alone."""
    event = os.environ["GITHUB_EVENT_NAME"]
    of = {need: [job["conclusion"] for job in jobs if job["name"] == need or job["name"].startswith(f"{need} (")]
          for need in json.loads(os.environ["NEEDS"])}
    due = of.pop("due", [])
    missing = [] if due in (["success"], ["failure"]) or (event == "pull_request" and due == ["skipped"]) else ["due"]
    if event == "schedule" and all(of.values()) and all(each == "skipped" for found in of.values() for each in found):
        return missing
    missing += [need for need, found in of.items() if not found or "skipped" in found]
    if len(of["test"]) != int(os.environ["CELLS"]) and "test" not in missing:
        missing.append(f"test ({len(of['test'])} of {os.environ['CELLS']})")
    return missing


def output(untested: str) -> None:
    """Hand the names of the untested cells to the workflow."""
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as file:
            file.write(f"untested={untested}\n")


def main() -> int:
    jobs: list[dict[str, Any]] = []
    for tried in range(TRIES):
        if tried:
            time.sleep(WAIT_SECONDS)
        jobs = [job for job in listed() if job["name"] not in AFTER]
        if all(job["status"] == "completed" for job in jobs) and not absent(jobs):
            break
    for job in jobs:
        print(f"{job['name']}: {job['conclusion'] or job['status']}")
    missing = absent(jobs)
    untested = [job["name"] for job in jobs if never_ran(job)]
    failed = [job for job in jobs if job["conclusion"] not in ("success", "skipped") and not never_ran(job)]
    if failed:
        print("These jobs didn't pass: " + ", ".join(job["name"] for job in failed))
    if missing:
        print("These jobs should have run, and nothing says they did: " + ", ".join(missing))
    if failed or missing:
        return 1
    if untested:
        output(", ".join(untested))
        print(f"::warning::Not tested, since each was cancelled before a runner took it: {', '.join(untested)}. Every other job passed.")
        return 0
    print("Every job passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
