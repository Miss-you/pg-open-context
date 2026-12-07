---
name: pg-pr
description: Use when asked to draft, open, update, or merge a pg-open-context GitHub pull request. Check the remote base, diff, verification, issue linkage, and merge gates.
---

# Deliver a pg-open-context pull request

Use `Miss-you/pg-open-context:main` unless the user specifies another target. Confirm the fetch and push remotes, base branch, head branch, and any linked issue explicitly. Opening, updating, and merging require explicit user authorization. Only the main session merges, and only after the user's explicit confirmation for that PR in that session.

## Prepare or publish

1. Fetch `origin` (`git fetch origin`). Inspect the merge base, commits, and three-dot diff against `origin/main`, plus worktree/index cleanliness. Compare the diff against the issue or ledger's acceptance criteria. Search for an existing PR from the head branch before creating one.
2. Follow [pg-commit](../pg-commit/SKILL.md) for `./scripts/verify.sh`, public-repo copyright red-line checks, and credential scanning before committing or pushing.
3. Describe the problem, reviewer-relevant changes, and checked behavior. Use `Closes #<number>` for a same-repo issue completed by the PR, or `Refs #<number>` for partial work. Record exact verification commands and observed results (including any skipped checks). Never paste full copyrighted essay text into the PR body.
4. When authorized, push the topic branch and open the PR:

```sh
gh pr create -R Miss-you/pg-open-context --base main --head <head> --title '<title>' --body-file <file>
```

Verify the PR URL, base, head SHA, issue linkage, and GitHub checks.

## Merge when authorized

1. Read `gh pr view <number> -R Miss-you/pg-open-context --json state,isDraft,baseRefName,baseRefOid,headRefOid,mergeable,mergeStateStatus,reviewDecision,reviews,comments,statusCheckRollup` and `gh pr checks <number> -R Miss-you/pg-open-context`. Read all unresolved threads using [the review query](../pg-review/references/github-review.md).
2. Confirm the PR is open, ready for review, conflict-free, and has no unresolved blocking threads or failed checks.
3. Refresh PR state and remote base tip (`git ls-remote origin refs/heads/main`) right before merging. Merge with:

```sh
gh pr merge <number> -R Miss-you/pg-open-context --match-head-commit <verified-head-sha>
```

4. Re-read remote state (`state`, `mergedAt`, `mergeCommit`) and report the result.
