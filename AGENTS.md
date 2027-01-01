# Working on tally

Two kinds of reader use this file: a session that can run skills (Claude or Codex), and a locally hosted builder that reads this file and its ticket and cannot run a skill. This is a public repository: nothing in any file, commit message or pull request may hold contact details, credentials, personal data, home-folder or other private paths, host names, network addresses, a person's name, a link to a session, or a private ticket number.

## Everyone

- Work in your own git worktree beside the clone, made from `origin/main`. Leave the main clone and other worktrees as they are.
- The rules are in `CODING_STANDARDS_SHARED.md`, then `CODING_STANDARDS.md`. The core is `tally/core`; effects go in `tally/shell`.
- The check command is `./checks/all.sh`. It takes no arguments. Exit 0: it passed, and a commit may follow. Exit 1: a stage failed; fix the code and run it again, and after three tries without progress stop and report. Exit 2: it could not run (a listed Python is missing, for example); stop and report, and install nothing.
- A test run by hand, outside `./checks/all.sh`, starts under `ulimit -f 200000; ulimit -v 4000000`.
- New tests go in `tests/by_value/` as `test_*.py`, or the check never runs them. Tally uses the standard library only. The check needs Ruff 0.14.10 from `RUFF` or `PATH`. The copies `checks/check_lint.py` and `ruff-shared.toml` are changed in Reed.
- These change only when the ticket says so; otherwise stop and report: `tests/by_value/core_check_data.json`, every test file already in `tests/by_value/` when the ticket starts, `checks/`, `.githooks/`, `.github/`, the standards files and this file. Never loosen a guard to get a green check.
- The commit hooks are switched on once per clone by its owner (`README.md`, "Commit hooks"). Before your first commit run `git config core.hooksPath`; when it does not print `.githooks`, stop and report. A refused commit means fix the text or stop and report.
- Merging and repository settings are the owner's.

## When you build

- The local builder never changes git configuration and never uses `--no-verify`. It commits on its branch with a short message that says what changed, then finishes with a short summary: the files changed, the check command and its last line. It does not push and does not open a pull request; the session that briefed it does.
- A session that can run skills also runs `code-review` before handoff, with the merge base as the fixed point and the ticket as the spec.
- A pull request body follows `.github/pull_request_template.md`, including "Red first" and "Merge danger".

## Read when

- reviewing: `CODING_STANDARDS_SHARED.md`, then `CODING_STANDARDS.md`
- what the checks do: `README.md`
