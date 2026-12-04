# Umbrella issues (groups)

Use a group when several candidates share one fix, and the user has agreed to track
them in one issue. Pass the groups file to `file` and `render` along with the
drafts (`--drafts "$W"/drafts-*.json "$W/groups.json"`).

## Format

A group definition is a draft with `group` and no `claim_id`. It takes the same
judgement fields as a claim's draft, plus an optional `summary`:

```json
{
  "group": "store-timeouts",
  "title": "Bound every store connect with store_connect_timeout",
  "summary": "Why these claims are tracked together, in one or two sentences.",
  "resolution": "code",
  "fix": "Markdown: the shared change, where, and the test that proves it.",
  "done_when": ["Optional. Replaces the default checklist."]
}
```

- `group`: the slug, lowercase letters, digits and hyphens. Keep it the same in later
  runs: an open issue with the same slug gets new members appended.
- `resolution`, `docs_justification` and `blocked_question` follow the same rules as
  for one claim ([drafting.md](drafting.md)). A `blocked` group gets `burndown-blocked`.
- The title has no `[CLM-NNNN]` prefix.

Each member is the claim's own draft with a `group` field added. Only `claim_id`,
`group` and `title` are needed: the title becomes the member's "Gap" cell in the
group's claims table. A member's own `fix` and `resolution` are ignored.

The simplest way to make a group is a short `python3 -I` script that writes
`groups.json` with the definition and sets `group` on the chosen drafts. Pick
members by claim id, not by matching text, and check the list with the user.
