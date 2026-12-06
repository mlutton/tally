# Working on tally

Two kinds of reader use this file: a session that can run skills (Claude or Codex), and a locally hosted builder that reads this file and its ticket and cannot run a skill. Public repository: no contact details, credentials, personal data, host names, addresses or private ticket numbers in any file, commit message or pull request.

## Everyone

- Work in your own git worktree beside the clone, made from `origin/main`. Leave the main clone and other worktrees as they are.
- The rules are in `CODING_STANDARDS_SHARED.md`, then `CODING_STANDARDS.md`. The core is `tally/core`; effects go in `tally/shell`.
- The check command is `./checks/all.sh`. It takes no arguments. Run it before every commit; the hosted job runs the same file.
- A test run by hand, outside `./checks/all.sh`, starts under `ulimit -f 200000; ulimit -v 4000000`.
- Once per clone, switch on the commit hooks: `git config core.hooksPath .githooks` and `git config tally.privateScan <the private-text scan program>`. The hooks refuse a commit whose author is not the clone's no-reply address or whose text fails the scan.
- Merging and repository settings are the owner's.

## When you build

- Commit on your branch with a short message that says what changed. Finish with a short summary: the files changed, the command you ran and its last line.
- A session that can run skills also runs `code-review` before handoff, with the merge base as the fixed point and the ticket as the spec.
- A pull request body follows `.github/pull_request_template.md`, including "Red first" and "Merge danger".

## Read when

- reviewing: `CODING_STANDARDS_SHARED.md`, then `CODING_STANDARDS.md`
- what the checks do: `README.md`
