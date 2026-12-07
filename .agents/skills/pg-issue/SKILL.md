---
name: pg-issue
description: Use when asked to draft, file, triage, or check for a duplicate GitHub issue about a pg-open-context bug, corpus parser gap, MCP feature, or task.
---

# File a pg-open-context issue

Use `Miss-you/pg-open-context` unless the user specifies another target. Search open and closed issues by symptom, component, and alternate terms. When search returns no matches, check recently filed issues as well. Open likely matches to compare scope and evidence.

```sh
gh issue list -R Miss-you/pg-open-context --state all --search '<symptom or component>' \
  --json number,title,state,url --limit 30
gh issue view <number> -R Miss-you/pg-open-context
```

Reuse a matching issue and return its URL. Create a separate issue when its scope is distinct and link any relevant prior issue.

- For a bug (parser, date/footnote extraction, FTS5 search, release validation, Go MCP server), describe observed behavior vs. expected behavior, affected `source_id` / slug or tool name, reproduction command, and sanitized output or failing test. Mark gaps in reproduction and label a suspected cause as a hypothesis.
- For a task, explain the need, scope, affected data layer (`raw` / `derived` / `structured`), and observable acceptance criteria.
- **Public repo red lines**: never paste full copyrighted Paul Graham essay text, `.mcp.json` bearer tokens, or private local paths into an issue body or attachment. Keep any quoted essay snippet short and cite `source_url`.
- Do not file retros, meeting notes, or process records; put them under `docs/` instead.

## Drafting vs. filing

Return the title, proposed labels, and body for a draft request. When filing is authorized, run:

```sh
gh issue create -R Miss-you/pg-open-context --title '<title>' --body-file <file>
```

Then open the returned URL with `gh issue view` to verify the created issue. If creation returns an ambiguous error, search for the proposed issue before retrying.
