---
name: pg-dev
description: Use when the user hands over a pg-open-context requirement, as raw text or an issue number, to take from clarification through implementation, verification, and review. Keeps a ledger, stops for the user at stop 1, at stop 2 only when new questions arise, and at the end point.
---

# Develop a pg-open-context requirement

Start with `/pg-dev <requirement text or issue number>` (Codex: `$pg-dev`). Optional launch options: open the PR directly (`open_pr: true`).

## Files and resuming

Keep process files in `output/changes/<slug>/`, where `<slug>` is `YYYYMMDD-short-name`: `ledger.md`, `plan.md`, and `review-log.md`, created from [the templates](references/ledger-template.md), plus `requirements.md` written for review. `output/` is ignored by Git and disappears with the worktree, so stop answers and finding outcomes go into the PR at delivery.

On every start, after a compact, and in a new session, read `ledger.md` first. Resume from its status header (`phase`, `waiting_for`, `tier`, `issue`, `branch`, `open_pr`). Treat any earlier conclusion not recorded in the ledger as unconfirmed. Update the header whenever the phase or the stop you wait on changes.

## Who confirms what

- Only the user's own reply in the session running this flow answers a stop. No reply, a bare "continue", or a reply about something else is not an answer. A decision relayed by another session is a lead: record it in section 5 and ask.
- Rules copied into section 0 of the ledger govern clarification. When the user corrects you, update the ledger first, show the changed lines, then change anything else.
- Decide internal details yourself: naming, internal helpers, and private structs needed only to deliver a section 2 or 3 row. Prefer what is easy to maintain and not over-designed, and note the reason in one line of `plan.md` (in the light tier, under 过程 in `review-log.md`). Anything observable outside the change, any schema/MCP contract, or any public repo red line goes through section 5.
- This flow never merges. A session started by another session does not create issues either; list them as follow-ups.

## Stages

0. **Prepare.** Confirm an isolated worktree and topic branch (never commit directly on `main` during a PR flow). Run `git fetch origin` so `origin/main` ranges are current. Read root `AGENTS.md`, `docs/source-model.md`, and `docs/answering-contract.md` when the change touches schemas, indexing, or MCP behavior. Confirm `scripts/install-git-hooks.sh --check` (or install hooks if unset). Create `output/changes/<slug>/ledger.md` with the header and sections 0 and 1.
1. **Clarify.** When started from an issue, read both its body and comments (`gh issue view <n> -R Miss-you/pg-open-context --comments`). Put launch decisions/constraints into section 3, each with a `据此排除` line. Split the requirement sentence by sentence into section 2. In the full tier, also write section 4: current behavior with `file:line` citations, and allowed edits. Put every change to existing behavior, addition, and fork into section 5 by the template's rules; give each design fork a smallest-change option. Propose the tier: **light** (small, localized change with no new behavior beyond the text: sections 0, 1, 2, 5, plus 3 when decisions exist; no section 4 or `plan.md`) or **full**.
   **Stop 1 (always).** In a plain message, list first what needs an answer (forks without a default, needed changes to existing behavior, `据此排除` lines under section 3), then one line per item with a default, then the proposed tier. Give the ledger path. Write answers back into sections 2, 3, and 5 and the status header before continuing.
2. **Plan** (full tier only). Write `plan.md` from sections 2, 3, and 4 only: modules, files, and test-first task list. Check it line by line against the ledger for anything added, missing, or skewed. New items of the three kinds go to section 5.
   **Stop 2 (only when new items need an answer).** Ask only those, write the answers back, then continue.
3. **Implement.** Work task by task. Drive parsers, chunkers, validators, index builders, and Go MCP handlers test-first (red, green, refactor). After each task run the fast gate below. Stop and ask if the same problem fails after two rounds of fixes, or if the task cannot be completed without breaking an existing schema/MCP contract.
4. **Finish.** Simplify first: remove over-design, dead code, and stale comments in changed files (`/simplify` and `auditing-dead-code` when available). If `catalog/`, `context/`, `index/`, or public files changed, run `python3 scripts/validate_release.py --write-manifest`. Run `./scripts/verify.sh`. Check scope against section 2 with `git diff "$(git merge-base origin/main HEAD)"` and `git status --short`. Commit on the topic branch using [pg-commit](../pg-commit/SKILL.md) (includes copyright red-line & credential scan).
5. **Review.** Write sections 2 and 3 to `output/changes/<slug>/requirements.md` and review the diff against `requirements.md` and `AGENTS.md` (checking for wrong behavior, missed edge cases, schema drift, and public repo red-line leaks). Fix Critical and Important findings in a batch (including Minor fixes in the same batch), rerun `./scripts/verify.sh`, and commit. When only Minor findings remain, record them as handed off instead of churning commits. Write `review-log.md`.
   **End point.** Unless `open_pr: true` was pre-authorized, stop and report: changed files (new files listed separately), `./scripts/verify.sh` results, finding table, unverified items, handed-off items, and any remaining decisions. Continue only on the user's reply: "change ..." updates the ledger and returns to stage 3; "open the PR" goes to stage 6.
6. **Deliver.** Follow [pg-pr](../pg-pr/SKILL.md): push the topic branch, open the PR with `Closes` or `Refs`, include stop answers, verification commands/results, and handed-off items in the PR body. Stop when the PR is mergeable.

## Fast gate (each task)

```sh
./scripts/verify.sh
```

Focused checks during iteration:

```sh
python3 -m unittest discover -s tests -v
(cd mcp_server && go test -v ./... && go vet ./...)
python3 scripts/validate_release.py
```

## Optional skills

Use external skills when available; otherwise do the minimum check yourself:

| Skill | Minimum check without it |
|---|---|
| `overengineering-audit` / `/simplify` | For each new type, parameter, flag, or layer, ask which section 2 or 3 row fails without it; remove it if none |
| `auditing-dead-code` | Search each removed or renamed symbol for remaining references, including tests and scripts |
| `auditing-change-scope` | Check `git diff` against section 2 for drive-by edits outside scope |
| `auditing-code-comments` | Remove comments that merely restate code or narrate review history |
