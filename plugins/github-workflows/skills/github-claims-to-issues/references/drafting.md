# Drafting a claim's issue

You are given a JSON list of claims from a claims-mcp ledger (`claims.json`). Each
one's latest verdict is `refuted` (the audit found the product doesn't do what the
claim says) or `not_enough_info` (the audit couldn't tell). Write one draft per
claim. A script renders the issue body from the claim itself: the statement,
metadata, verdict, evidence and checklist. Your draft supplies only the judgement.

**The claim is the specification. The goal is a product that matches it.**

## Output

Write a JSON array to the output path you were given, one object per claim:

```json
{
  "claim_id": "CLM-0438",
  "title": "begin_entitlement locks the target membership before the catalog row",
  "resolution": "code",
  "fix": "Markdown: what to change, where, and the test that proves it.",
  "docs_justification": "Only when resolution is docs.",
  "blocked_question": "Only when resolution is blocked.",
  "done_when": ["Optional. Replaces the default checklist."]
}
```

- **`title`**: under 80 characters, naming the behaviour that is wrong or unproven
  in the product. The script adds the `[CLM-NNNN]` prefix.
- **`fix`**: concrete. Name the files and functions (from `artifacts`, evidence
  locators and anchors), the change, and the test or recorded evidence that will
  show the claim holds. Write in the imperative.
- **`done_when`**: leave it out to get the default (the product does what the
  claim states, shown by a test or recorded evidence, and the claim is re-audited
  to `supported`). Give your own list only when the default doesn't fit.

## Choosing the resolution

Read the statement, the latest verdict's rationale and its evidence, and the
earlier verdicts. If you have the repository checkout, open the files the evidence
points to. Then pick one resolution:

### `code` (the default)

A change to code, tests, configuration, build or CI scripts, or tooling can make the
claim true. The fix makes the product do what the claim says. It changes
documentation only so that the docs describe the corrected behaviour.

- **Refuted:** change the product to do what the claim states, and add a test
  that fails before the change and passes after.
- **Not enough info:** first produce the missing evidence through the product,
  with a test, an assertion, logging or a script output that records the fact.
  Then, if that evidence shows the product differs from the claim, change the
  product. Say both steps in the fix.
- **Claims about a process or a past run** (for example "the gate ran with
  NEXTEST_TEST_THREADS=12"): the code fix makes the process record the fact from
  now on, for example a gate script that prints the setting. Say that the past run
  itself can't be re-proved, so the re-audit checks the next run.

### `docs` (rare)

Use this only when **no** code change could make the claim true, because the
claim is about the documentation itself (a broken link, a wrong file path in a
README, a doc that contradicts itself) and not about the product's behaviour.
`docs_justification` must say why no code change would do. "The docs are
wrong and the code is right" does **not** qualify: the claim is the
specification, so that case is `code` or `blocked`.

### `blocked` (whenever in doubt)

Use this when you can't tell whether the product or the specification should
change. For example:

- the rationale or evidence says the product's behaviour is deliberate (a later
  decision, a rule in a lessons or design file, a security reason);
- the claim contradicts another claim, a design document or a safety rule;
- making the claim true would remove a safeguard, break a public interface, or
  needs a product decision;
- the claim is too vague to test, or you can't find what it refers to.

`blocked_question` names the decision and its two options, for example: "Should
begin_entitlement lock the catalog row before the target's membership row, as
CLM-0438 states, or keep the users, teams, catalogs order that lessons.md
requires (and the claim be restated)?" The `fix` still describes the code change
for the case where the claim stands, so the burndown can proceed once a person
answers.

## The auditor's `Fix:` line

Each claim's `suggested_fix` is the latest verdict's `Fix:` text. Auditors often
suggest restating the claim or editing the docs. **Don't copy that.** Use the
auditor's findings, and choose the fix by the rules above:

- If the `Fix:` says to reword docs or restate the claim, ask whether a code change
  could make the claim as written true instead. If yes, write that (`code`). If
  the auditor gave a reason the code is right (it's deliberate, or it's a rule),
  use `blocked`, with the auditor's option as one side of the question.
- If the `Fix:` already names a code or test change, keep it and make it precise.

## Limits

- Read files only. Don't edit the repository, run git commands that change it,
  file issues, or write to `claims.json`.
- Every claim in your batch gets exactly one draft. If you can't make sense of a
  claim, draft it as `blocked` and put what is unclear in the question.
