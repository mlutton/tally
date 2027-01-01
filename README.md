# tally

A transcript ingester, early. Nothing is stable.

The ingester in this repository is built from small tickets, each by one of these: a locally hosted open-weight model through the `pi` coding harness, Codex or Claude. The design, the tests and the review are done with Claude or Codex.

The top-level Python package `tally` is not published, and it shares its name with an unrelated package on PyPI. Do not install that one in its place.

## Use

The command line has three commands, `ingest`, `quota` and `report`. Run them from the repository root:

```
python3 -m tally.shell.cli ingest --source claude|codex --root <source-folder> --db <database-file> [--archive <folder>]
python3 -m tally.shell.cli quota --now <epoch seconds> < request.json
python3 -m tally.shell.cli report --db <database-file> --from <epoch seconds> --to <epoch seconds>
```

`quota` says how fast a usage quota is being used up: it takes one request on standard input and prints one JSON line. `docs/spec.md`, "Quota", states the request, the reply and the refusals. A caller that depends on it pins a commit of tally and runs the command from a copy of that commit's `tally/` folder, with the folder that holds `tally/` on `PYTHONPATH`; it needs the standard library only.

`report --db <database-file>` reads a tally database and prints one JSON line of what it holds between two epoch seconds, `--from` inclusive and `--to` exclusive: per vendor, the stored span, totals, one row per model, and at most five top sessions with their subagents. It opens the database read-only, reads it in one read transaction, and reads no clock of its own. `docs/spec.md`, "Report", states the reply and the refusals.

`ingest` reads Claude transcripts (`<root>/<project>/*.jsonl`) or Codex rollouts (`<root>/YYYY/MM/DD/rollout-*.jsonl`) and stores one row per model call and one per session, with token counts. It also reads Claude subagent files (`agent-*.jsonl` below `<root>/<project>/<session>/subagents/`), each as its own session, and links one to its parent when its `.meta.json` sidecar names an `Agent` call the parent made.

The database is a SQLite file with two tables, `sessions` and `turns`. The command creates it when the path names nothing; an existing file must be a tally database of this version, and the path must not be under `--root` or the `--archive` folder. Running again reads what was appended to a file since the last run.

With `--source codex`, `--archive <folder>` also reads the folder Codex moves archived sessions into. A session stored before it was archived is not counted twice.

Compressed Codex files (`.jsonl.zst`) are read too, and need Python 3.14 or later built with zstd.

Success prints one JSON line with `files`, `inserted_turns` and `pending_files`. A file it cannot count is refused on its own line on standard error and left unstored, and the run goes on: it then ends with exit 3 and the success line has one more key, `refused_files`, reason word to count. A refusal that is not one file's own (such as a database that cannot be written) stops the run with exit 1; files stored before it stay stored. Claude resume and compaction records add no call and no tokens. `docs/spec.md` has the refusal words, the counting rules and, under "Command", which described behaviour is built.

## Layout

- `tally/core`: decisions, as pure modules. The shared check `tests/by_value/test_the_core_has_no_effects.py` reads their source and fails on an effect. Its data is `tests/by_value/core_check_data.json`.
- `tally/shell`: everything that reads a file, a clock or a database.

## Checking a change

Python 3.12 or later. Tally itself uses the standard library only. The supported versions, 3.12, 3.13 and 3.14, are listed in `checks/python-versions`.

The check also needs Git and Ruff 0.14.10, pinned in `requirements-dev.txt`. It finds Ruff through `RUFF` or `PATH`. The copies `checks/check_lint.py` and `ruff-shared.toml` are changed in Reed.

```
./checks/all.sh
```

The stages, in order: `lint` (Ruff, once), `imports` (every module imports, and every import written inside a function resolves), `core` (the shared core check), `tests` (the whole suite, `python3 -m unittest discover -s tests/by_value`), then `tests on X.Y` for each other listed version. Every listed version must be installed: `pythonX.Y` on `PATH`, or one that `uv python find` finds (`uv python install X.Y`). Exit 0 means it passed, 1 that a stage failed, 2 that it could not run, 3 that an argument was given. The hosted job (`.github/workflows/check.yml`) installs the pinned Ruff and runs the same file for every pull request, one job per listed version.

Each stage runs under a file-size limit of 200,000 blocks (512 bytes each under `sh`), an address-space limit of 4,000,000 KB and a 300-second timeout, so a runaway test is stopped instead of using up the machine's memory.

The tests alone: `python3 -m unittest discover -s tests/by_value`.

## Commit hooks

Once per clone: `git config core.hooksPath .githooks`, and `git config tally.privateScan <the private-text scan program>`. The hooks refuse a commit whose author or committer is not the clone's GitHub no-reply address, and a commit whose message or staged files fail the scan. `git commit --no-verify` and commits made by rebase or cherry-pick are not covered.
