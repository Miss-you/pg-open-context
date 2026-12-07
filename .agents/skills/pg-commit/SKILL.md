---
name: pg-commit
description: Use when asked to draft a commit message or create a Git commit for pg-open-context. Inspect the index and working tree, run verification, and scan for credentials and copyrighted full texts.
---

# Commit pg-open-context changes

1. Run `git status --short`, `git diff --cached`, and `git diff`. Read untracked files under consideration. Preserve unrelated changes and staging; if unrelated staged hunks make intent ambiguous, ask before changing the index.
2. Run `./scripts/verify.sh` (Python unit tests, Go tests & `go vet`, and `scripts/validate_release.py`). If public files, `catalog/`, `context/`, or `index/` changed, regenerate `release-manifest.json` with `python3 scripts/validate_release.py --write-manifest` and re-verify. Record any failures or skips honestly.
3. For a message-only request, draft from the inspected diff. For an authorized commit, stage only inspected paths or hunks. Review `git diff --cached --stat`, `git diff --cached --check`, and the final staged diff.
4. **Public repo red-line & credential scan**:
   - Confirm ZERO staged files live under `corpus/`, `data/`, `output/`, or match `.mcp.json`, `.mcp.local.json`, `.env`.
   - Inspect staged additions for bearer tokens, API keys, private keys, or full copyrighted Paul Graham essay text. Keep matched secret values out of output and stop if the commit would expose a credential or copyrighted full text.
5. Keep formatting/refactoring commits separate from behavior-changing commits when practical. Never pass `--no-verify` to bypass `.githooks/` guards.
6. Use concise Conventional Commit style (`feat:`, `fix:`, `docs:`, `chore:`, `test:`) naming the behavior or contract changed. Commit only when requested, then report the SHA, actual checks run, and any work left unstaged.
