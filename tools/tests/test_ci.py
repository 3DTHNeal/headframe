"""CI costs little enough for a project made from here to run it privately on GitHub's free allowance, without skipping any
operating system, and never says a run passed when a job in it didn't.

Pull requests run on Linux only, the cheapest runner. Windows and macOS run on a schedule and on demand, and a scheduled
run that fails is reported in an issue. These read ci.yml as text, since the tools carry no YAML parser."""
import contextlib
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from support import CODE_ROOT

import ci_passed

WORKFLOW = (CODE_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def triggers() -> str:
    return "\n" + WORKFLOW.split("\non:\n", 1)[1].split("\n\n", 1)[0]


class Triggers(unittest.TestCase):
    def test_pull_requests_a_schedule_and_a_manual_run_start_ci(self):
        self.assertIn("\n  pull_request:", triggers())
        self.assertIn("\n  workflow_dispatch:", triggers())
        self.assertRegex(triggers(), r"\n  schedule:\n    - cron: \"[0-9*,/ -]+\"")

    def test_a_merge_to_main_does_not_run_ci_again(self):
        # The pull request already ran on the merge commit, and the schedule covers main.
        self.assertNotIn("\n  push:", triggers())


class OperatingSystems(unittest.TestCase):
    def matrix(self) -> tuple[list[str], list[str]]:
        line = re.search(r"^ +os: \$\{\{ fromJSON\((.*)\) \}\}$", WORKFLOW, re.MULTILINE)
        assert line, "the test matrix's os isn't chosen by an expression"
        chosen = re.fullmatch(r"github\.event_name == 'pull_request' && '(\[[^']*\])' \|\| '(\[[^']*\])'", line[1])
        assert chosen, f"the os expression isn't the expected shape: {line[1]}"
        return json.loads(chosen[1]), json.loads(chosen[2])

    def test_a_pull_request_tests_on_linux_alone(self):
        self.assertEqual(self.matrix()[0], ["ubuntu-latest"])

    def test_one_linux_cell_reaches_its_temporary_folder_through_a_link(self):
        # As macOS does, so a path compared as the test spelled it fails on a pull request, which has no Windows or macOS.
        self.assertIn('ln -s "$(mktemp -d)" "$RUNNER_TEMP/linked"\n          TMPDIR="$RUNNER_TEMP/linked" python -m unittest', job("test"))

    def test_the_scheduled_run_tests_every_operating_system(self):
        self.assertEqual(sorted(self.matrix()[1]), ["macos-latest", "ubuntu-latest", "windows-latest"])

    def test_the_final_check_expects_every_cell(self):
        pythons = re.search(r"^ +python: (\[.*\])$", WORKFLOW, re.MULTILINE)
        assert pythons
        on_a_pull_request, otherwise = (len(systems) * len(json.loads(pythons[1])) for systems in self.matrix())
        self.assertIn(f"CELLS: ${{{{ github.event_name == 'pull_request' && {on_a_pull_request} || {otherwise} }}}}\n", job("all-passed"))

    def test_no_other_job_leaves_linux(self):
        runners = re.findall(r"^ +runs-on: (.*)$", WORKFLOW, re.MULTILINE)
        self.assertEqual(sorted(set(runners)), ["${{ matrix.os }}", "ubuntu-latest"])


# A gh that answers from a folder: each call is logged, and the first file whose name is in the call is its answer, read
# through the call's own --jq.
GH = """#!/usr/bin/env bash
echo "$*" >> "$ANSWERS/calls.log"
filter=.
for ((i = 1; i <= $#; i++)); do [ "${!i}" = --jq ] && { next=$((i + 1)); filter=${!next}; }; done
for file in "$ANSWERS"/*.json; do
  name=$(basename "$file" .json)
  case "${*//\\//_}" in *"$name"*) exec jq -rc "$filter" "$file" ;; esac
done
"""


@unittest.skipUnless(os.name == "posix" and shutil.which("bash") and shutil.which("jq"), "needs bash and jq")
class Schedule(unittest.TestCase):
    """The scripts of `due` and `report`, run as CI runs them with GitHub's answers made up."""

    def run_step(self, name: str, answers: dict[str, object], code: int = 0, **env: str) -> tuple[str, str]:
        """Run the job's one script, which exits with `code`. Returns what it wrote to GITHUB_OUTPUT and its calls to gh."""
        script = textwrap.dedent(re.split(r"        run: (?:\|\n)?", job(name), maxsplit=1)[1].split("\n\n", 1)[0])
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder)
            (place / "gh").write_text(GH, encoding="utf-8")
            (place / "gh").chmod(0o755)
            for call, answer in answers.items():
                (place / f"{call}.json").write_text(json.dumps(answer), encoding="utf-8")
            done = subprocess.run(["bash", "-e", "-c", script], cwd=CODE_ROOT, capture_output=True, text=True, check=False, env={
                **os.environ, "PATH": f"{place}{os.pathsep}{os.environ['PATH']}", "ANSWERS": folder,
                "GITHUB_OUTPUT": str(place / "output"), **env})
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
            read = [(place / each).read_text(encoding="utf-8") if (place / each).exists() else "" for each in ("output", "calls.log")]
        return read[0], read[1]

    def due(self, last: list[dict[str, object]], conclusions: tuple[str, ...] = (), event: str = "schedule") -> bool:
        answers = {"workflows_ci.yml_runs": {"workflow_runs": last},
                   "runs_7_jobs": {"jobs": [{"conclusion": each} for each in conclusions]}}
        return "due=true" in self.run_step("due", answers, REPO="o/r", EVENT=event, SHA="abc")[0]

    def test_main_is_tested_unless_that_commit_passed_on_every_system(self):
        passed: list[dict[str, object]] = [{"id": 7, "head_sha": "abc"}]
        self.assertFalse(self.due(passed, ("success", "skipped")))
        self.assertTrue(self.due(passed, ("success", "cancelled")), "a macOS cell found no runner")
        self.assertTrue(self.due(passed, ("success",), event="workflow_dispatch"))
        self.assertTrue(self.due([{"id": 7, "head_sha": "older"}], ("success",)))
        self.assertTrue(self.due([]))

    def all_passed(self, *macos: dict[str, object], code: int) -> str:
        jobs = [{**each, "steps": [{}] * int(str(each["steps"]))} for each in (*LINUX, *WINDOWS, *macos)]
        said, calls = self.run_step("all-passed", {"attempts_1_jobs": {"jobs": jobs}}, code=code, GITHUB_REPOSITORY="o/r",
                                    GITHUB_RUN_ID="7", GITHUB_RUN_ATTEMPT="1", **RUN)
        self.assertIn("repos/o/r/actions/runs/7/attempts/1/jobs?per_page=100", calls)
        return said

    def test_the_final_check_fails_the_job_or_names_what_went_untested(self):
        tested = ran("test (macos-latest, 3.11)")
        self.assertEqual(self.all_passed(tested, ran("test (macos-latest, 3.14)"), code=0), "")
        self.assertEqual(self.all_passed(tested, NO_RUNNER, code=0), "untested=test (macos-latest, 3.14)\n")
        self.assertEqual(self.all_passed(tested, ran("test (macos-latest, 3.14)", "cancelled", 4), code=1), "")
        self.assertEqual(self.all_passed(tested, ran("test (macos-latest, 3.14)", "failure"), code=1), "")

    def report(self, result: str, untested: str = "", issue: bool = True) -> str:
        found = [{"number": 7, "title": "Scheduled CI failed on main"}] if issue else []
        return self.run_step("report", {"issue list": found}, RESULT=result, UNTESTED=untested, RUN="https://run",
                             TITLE="Scheduled CI failed on main")[1].split("\n", 1)[1]

    def test_a_failed_run_opens_an_issue_or_says_so_on_the_open_one(self):
        self.assertIn("issue create", self.report("failure", issue=False))
        self.assertIn("issue comment 7", self.report("failure"))

    def test_only_an_issue_the_workflow_opened_is_touched(self):
        # Anyone can open one under the same title on a public repository.
        self.assertIn("issue list --app github-actions --state open", self.run_step(
            "report", {}, RESULT="failure", UNTESTED="", RUN="https://run", TITLE="Scheduled CI failed on main")[1])

    def test_only_a_pass_on_every_system_closes_the_issue(self):
        self.assertIn("issue close 7", self.report("success"))
        self.assertEqual(self.report("success", "test (macos-latest, 3.14)"), "")
        self.assertEqual(self.report("success", issue=False), "")


class ScheduledFailures(unittest.TestCase):
    def test_the_report_may_write_issues_and_is_told_what_wasnt_tested(self):
        self.assertIn("issues: write", job("report"))
        self.assertIn("UNTESTED: ${{ needs.all-passed.outputs.untested }}", job("report"))
        self.assertIn("untested: ${{ steps.judged.outputs.untested }}", job("all-passed"))


def job(name: str) -> str:
    """The text of one job, up to the next."""
    return re.split(r"\n  [a-z-]+:\n", WORKFLOW.split(f"\n  {name}:\n", 1)[1], maxsplit=1)[0]


class Gate(unittest.TestCase):
    GATED = "    needs: due\n    if: ${{ !cancelled() && (github.event_name == 'pull_request' || needs.due.outputs.due == 'true') }}\n"

    def test_a_scheduled_run_skips_main_it_already_passed(self):
        self.assertIn("    if: github.event_name != 'pull_request'\n", job("due"))
        self.assertIn("event=schedule&status=success&branch=main", job("due"))

    def test_every_check_runs_on_a_pull_request_and_waits_for_the_gate_otherwise(self):
        # Without !cancelled(), a pull request's skipped gate would skip these too, and all-passed would stay green.
        for name in ("lint", "test", "bare-run", "privacy"):
            with self.subTest(name):
                self.assertIn(self.GATED, job(name))

    def test_all_passed_judges_the_gate_and_every_check(self):
        self.assertIn("    if: always()\n    needs: [lint, due, test, bare-run, privacy]\n", job("all-passed"))
        self.assertIn("python3 tools/ci_passed.py", job("all-passed"))
        self.assertNotIn("needs.*.result }}", job("all-passed"))
        for wired in ("      - id: judged\n", "          GH_TOKEN: ${{ github.token }}\n", "          NEEDS: ${{ toJSON(needs) }}\n",
                      "      actions: read\n", "      contents: read\n"):
            with self.subTest(wired):
                self.assertIn(wired, job("all-passed"))

    def test_every_system_has_a_step_that_runs_the_tests(self):
        gate = "      - if: steps.passed.outputs.cache-hit != 'true' && "
        for when, run in (("!matrix.coverage && runner.os != 'Linux'", "python -m unittest discover -s tools/tests"),
                          ("matrix.coverage", "python -m coverage run -m unittest discover -s tools/tests")):
            with self.subTest(when):
                self.assertIn(f"{gate}{when}\n        run: {run}\n", job("test"))
        self.assertIn(f"{gate}!matrix.coverage && runner.os == 'Linux'\n        run: |\n          ln -s ", job("test"))

    def test_only_a_scheduled_run_is_reported(self):
        self.assertIn("    if: always() && github.event_name == 'schedule'\n    needs: all-passed\n", job("report"))


def ran(name: str, conclusion: str | None = "success", steps: int = 9, status: str = "completed") -> dict[str, object]:
    return {"name": name, "status": status, "conclusion": conclusion, "steps": steps}


LINUX = [ran("lint"), ran("due"), ran("bare-run"), ran("privacy"), ran("test (ubuntu-latest, 3.11)"), ran("test (ubuntu-latest, 3.14)")]
WINDOWS = [ran("test (windows-latest, 3.11)"), ran("test (windows-latest, 3.14)")]
MACOS = [ran("test (macos-latest, 3.11)"), ran("test (macos-latest, 3.14)")]
NO_RUNNER = ran("test (macos-latest, 3.14)", "cancelled", steps=0)
CHECKS = ("lint", "test", "bare-run", "privacy")
RUN = {"GITHUB_EVENT_NAME": "schedule", "NEEDS": json.dumps(dict.fromkeys(("due", *CHECKS), {})), "CELLS": "6"}
PULL_REQUEST = {**RUN, "GITHUB_EVENT_NAME": "pull_request", "CELLS": "2"}


class AllPassed(unittest.TestCase):
    """tools/ci_passed.py, run on the job lists GitHub gives."""

    def judge(self, *answers: list[dict[str, object]], run: dict[str, str] = RUN) -> tuple[int, str, str]:
        given = itertools.chain(answers, itertools.repeat(answers[-1]))
        out = io.StringIO()
        with mock.patch.dict(os.environ, run), mock.patch.object(ci_passed.time, "sleep"), \
                mock.patch.object(ci_passed, "listed", side_effect=lambda: next(given)), \
                mock.patch.object(ci_passed, "output") as output, contextlib.redirect_stdout(out):
            code = ci_passed.main()
        return code, out.getvalue(), output.call_args[0][0] if output.called else ""

    def test_every_job_passed(self):
        after = [ran("report", None, 0, "queued"), ran("all-passed", None, 1, "in_progress")]
        code, said, untested = self.judge([*LINUX, *WINDOWS, *MACOS, *after])
        self.assertEqual((code, untested), (0, ""))
        self.assertIn("Every job passed.", said)
        on_a_pull_request = [ran("due", "skipped", 0) if each["name"] == "due" else each for each in LINUX]
        self.assertEqual(self.judge(on_a_pull_request, run=PULL_REQUEST)[0], 0)

    def test_only_a_scheduled_run_may_skip_every_check(self):
        skipped = [ran(name, "skipped", 0) for name in CHECKS]
        self.assertEqual(self.judge([ran("due"), *skipped])[0], 0)
        self.assertEqual(self.judge([ran("due", "failure"), *skipped])[0], 1)
        self.assertEqual(self.judge([ran("due", "skipped", 0), *skipped])[0], 1)
        self.assertEqual(self.judge([ran("due", "skipped", 0), *skipped], run=PULL_REQUEST)[0], 1)
        self.assertEqual(self.judge([ran("due"), *skipped], run={**RUN, "GITHUB_EVENT_NAME": "workflow_dispatch"})[0], 1)

    def test_a_job_that_isnt_listed_fails(self):
        whole = [*LINUX, *WINDOWS, *MACOS]
        for gone in whole:
            with self.subTest(gone["name"]):
                code, said, _ = self.judge([each for each in whole if each is not gone])
                self.assertEqual(code, 1)
                self.assertIn("nothing says they did", said)
                self.assertNotIn("Every job passed", said)
        self.assertEqual(self.judge([ran("due")])[0], 1)

    def test_the_runs_that_were_called_passed_fail(self):
        # 2026-12-17 and 2026-12-21: both Windows cells and one macOS cell failed, the other macOS cell got no runner,
        # and needs.test.result was success.
        failed = [ran(each["name"], "failure") for each in WINDOWS]
        code, said, _ = self.judge([*LINUX, *failed, ran("test (macos-latest, 3.11)", "failure"), NO_RUNNER])
        self.assertEqual(code, 1)
        self.assertIn("test (windows-latest, 3.14): failure", said)
        self.assertIn("test (macos-latest, 3.11): failure", said)
        self.assertNotIn("Every job passed", said)

    def test_a_macos_cell_no_runner_took_is_untested_not_passed(self):
        code, said, untested = self.judge([*LINUX, *WINDOWS, MACOS[0], NO_RUNNER])
        self.assertEqual((code, untested), (0, "test (macos-latest, 3.14)"))
        self.assertIn("Not tested", said)
        self.assertNotIn("Every job passed", said)

    def test_nothing_else_that_didnt_pass_is_let_through(self):
        whole = [*LINUX, *WINDOWS, *MACOS]
        for name, conclusion, steps in (
            ("test (macos-latest, 3.14)", "cancelled", 4),  # Stopped part way, as at its time limit.
            ("test (macos-latest, 3.14)", "failure", 0),  # Never started, as over a spending limit.
            ("test (windows-latest, 3.14)", "cancelled", 0),
            ("test (ubuntu-latest, 3.14)", "cancelled", 0),
            ("lint", "timed_out", 3), ("privacy", "action_required", 0), ("lint", "neutral", 0), ("lint", None, 0),
        ):
            with self.subTest(name=name, conclusion=conclusion, steps=steps):
                self.assertEqual(self.judge([ran(name, conclusion, steps) if each["name"] == name else each for each in whole])[0], 1)

    def test_no_jobs_at_all_fails(self):
        self.assertEqual(self.judge([])[0], 1)
        self.assertEqual(self.judge([ran("all-passed", None, 1, "in_progress")])[0], 1)

    def test_a_job_the_api_still_calls_running_is_asked_about_again(self):
        running = [*LINUX, *WINDOWS, MACOS[0], ran("test (macos-latest, 3.14)", None, 9, "in_progress")]
        self.assertEqual(self.judge(running, [*LINUX, *WINDOWS, *MACOS])[0], 0)
        self.assertEqual(self.judge(*[running] * ci_passed.TRIES)[0], 1)

    def test_the_list_is_read_whole_from_what_gh_prints(self):
        lines = "\n".join(json.dumps(each) for each in LINUX) + "\n"
        environ = {"GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "2"}
        with mock.patch.dict(ci_passed.os.environ, environ), \
                mock.patch.object(ci_passed.subprocess, "run", return_value=mock.Mock(stdout=lines)) as asked:
            self.assertEqual(ci_passed.listed(), LINUX)
        self.assertIn("--paginate", asked.call_args[0][0])
        self.assertTrue(asked.call_args[1]["check"])  # A refused call fails the job rather than reading as no jobs.
        self.assertIn("repos/o/r/actions/runs/7/attempts/2/jobs?per_page=100", asked.call_args[0][0])


class Hooks(unittest.TestCase):
    def test_git_keeps_every_hook_executable(self):
        # Linux and macOS skip a hook git stores without its executable bit. Windows doesn't care, so it goes unseen.
        listed = subprocess.run(
            ["git", "ls-files", "-s", "--", ".githooks"], cwd=CODE_ROOT, capture_output=True, text=True, check=True
        ).stdout.splitlines()
        self.assertTrue(listed)
        for entry in listed:
            with self.subTest(entry.split("\t")[1]):
                self.assertEqual(entry.split()[0], "100755")


if __name__ == "__main__":
    unittest.main()
