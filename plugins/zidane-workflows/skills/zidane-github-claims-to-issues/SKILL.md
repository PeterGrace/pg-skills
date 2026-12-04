---
name: zidane-github-claims-to-issues
description: "Use when a GitHub repository has a claims-mcp ledger (`claims.json`) and the user wants every refuted or not_enough_info claim turned into its own tracking issue, labelled `accepted` so zidane-github-issue-burndown can work it, skipping claims that already have an issue. Each issue asks for the product to be changed to match the claim (its specification), with documentation changes only when no code change can make the claim true and `burndown-blocked` when in doubt. Triggers on \"file issues for the refuted claims\", \"turn claims.json into issues\", \"open an issue per failing claim\", \"track the not-enough-info claims\", or \"reconcile the claims ledger with the issue tracker\". For zidane; in Claude Code use `github-workflows:github-claims-to-issues` instead."
---

# Claims ledger to GitHub issues

Read a repository's `claims.json` (the claims-mcp ledger), find every claim whose
latest verdict is `refuted` or `not_enough_info`, and file one issue per claim that
doesn't already have one. Each issue carries the claim, the audit's findings and
evidence, and a suggested fix, and is labelled `accepted` so
`zidane-github-issue-burndown` picks it up.

**The claim is the specification. The product changes to match it.** A suggested
fix changes code, tests, configuration or scripts. It changes documentation only
when no code change could make the claim true. When you're not sure which side
should move, the issue gets `burndown-blocked` and states the question a person
must answer. Never resolve doubt by proposing a documentation change.

zidane's shell can't read the skill directory, so copy the script out first. At the
start of every run (and on resuming one), from inside a project checkout, set
`S=$(git rev-parse --path-format=absolute --git-common-dir)/coordinator/bin`, run
`mkdir -p "$S"`, read `scripts/claims_to_issues.py` with `skills_read` and write it
to `$S/claims_to_issues.py` with `write_file`. Recopy on each run rather than
trusting an older copy. Run it by absolute path with `shell`:
`python3 -I $S/claims_to_issues.py ...`.

## 1. Set up

1. Resolve the repository to `OWNER/REPO` (`gh repo view --json nameWithOwner -q
   .nameWithOwner` inside a checkout, or the name the user gave), and its default
   branch (`gh repo view "$REPO" --json defaultBranchRef -q .defaultBranchRef.name`,
   call it `$DEFAULT_BRANCH`). Note a local checkout's path (`$CHECKOUT`) if there
   is one: step 3 rechecks there, and drafters read code there.
2. Make a work directory that zidane's shell and subagents can reach, under the
   same coordinator directory: `W=$(mktemp -d "$S/../claims.XXXXXX")`.
3. Get the ledger as it is on the default branch:

   ```bash
   gh api -H "Accept: application/vnd.github.raw" "repos/$REPO/contents/claims.json" > "$W/claims.json"
   ```

   If that 404s, find it with `gh api "repos/$REPO/git/trees/HEAD?recursive=1" --jq
   '.tree[].path | select(endswith("claims.json"))'` and fetch that path. If the
   user named a local ledger file, use it instead. Never edit the ledger: it is
   sealed, and claims-mcp refuses writes after a hand edit.
4. Download the complete issue list, open and closed:

   ```bash
   gh issue list -R "$REPO" --state all --limit 100000 \
     --json number,title,body,state,closedAt,url > "$W/issues.json"
   ```

## 2. Find the candidates

```bash
python3 -I $S/claims_to_issues.py candidates \
  --ledger "$W/claims.json" --issues "$W/issues.json" --out "$W/candidates.json"
```

A claim is a candidate when it is active (not retired), its latest verdict is
`refuted` or `not_enough_info`, and nothing covers it. The script prints how many
it skipped for each of these reasons:

| Reason | Meaning |
|---|---|
| `pr-narrative` | The claim is tagged `pr-narrative`: it is about a pull request's own text or what its author ran, not the product. Retire it; don't file it. |
| `open-issue` | An open issue names the claim id in its title or body. |
| `awaiting-reaudit` | A closed issue names it and closed after the latest verdict: the fix landed and the claim waits for a re-audit, not a new issue. |
| `covered-by-children` | A child claim (one `derived_from` it) also fails and gets its own issue. |
| `stale-rollup` | A child that was failing when the parent's verdict was recorded has since been retired or become supported. The verdict is out of date: the claim needs a re-audit (claims-mcp `recheck`), not an issue. |

A claim whose only issues closed **before** its latest verdict is a candidate
again. Its record lists them in `previous_issues`, and the new issue links them.

`candidates.json` is a list of claim records without seals, plus `parents`
(statements of the claims it derives from), `previous_issues` and
`suggested_fix` (the latest verdict's `Fix:` text).

If there are no candidates, report the skip counts and stop. If a `stale-rollup`
claim already has an open issue (filed before this check existed), comment on that
issue that the claim needs a re-audit rather than a code change.

## 3. Check that the verdicts are current

A verdict recorded before the code changed may no longer hold: a refuted claim may
have been fixed since, and a not-enough-info claim may now be decidable. Filing
on such a verdict sends the burndown after work that is already done. Check
with claims-mcp's `recheck`, which compares every anchor in the ledger with HEAD.

1. Get a checkout at the default branch's HEAD, with full history (recheck needs
   the recorded commits). With a local checkout, add a detached worktree and
   remove it when you are done:

   ```bash
   git -C "$CHECKOUT" fetch -q origin
   git -C "$CHECKOUT" worktree add -q --detach "$W/head" "origin/$DEFAULT_BRANCH"
   ```

   Without one, `gh repo clone "$REPO" "$W/head"` (not shallow). Check that
   `$W/head/claims.json` (or the ledger's path) is the same file as
   `$W/claims.json` (`cmp`). If it isn't, the default branch moved: fetch both again.
2. Run recheck. It exits 1 whenever any anchor is out of date, which is normal for
   a large ledger:

   ```bash
   (cd "$W/head" && claims-mcp recheck --catalog claims.json --json > "$W/recheck.json"); true
   python3 -I $S/claims_to_issues.py drift --recheck "$W/recheck.json" \
     --candidates "$W/candidates.json" --keep "$W/current.json"
   ```

   `drift` lists the candidates whose verdict is in doubt: the claim's source
   anchor, or an anchor on evidence that the latest verdict cites, has changed,
   gone missing or been overturned since it was recorded. Anchors that only moved
   to new line numbers don't count. It exits 1 if it lists any.
3. If it lists none, go on with `candidates.json`. If it lists some, ask the user
   which of these to do:
   - **Re-audit them first** (recommended). Re-audit each listed claim against
     HEAD with the `claims-audit` skill, get the updated `claims.json` onto the
     default branch, and start this skill again from step 1.
   - **File the rest now.** `cp "$W/current.json" "$W/candidates.json"`, and
     report the left-out ids as needing a re-audit.
   - **File them all anyway.** Each listed claim's issue then needs a note on
     which anchors changed.

   If the user already said to file without asking, take **File the rest now**.
4. Remove the worktree: `git -C "$CHECKOUT" worktree remove "$W/head"`.

To check issues already filed, run `drift` the same way with a candidates file
built from those claims (`candidates` against an issue list from before they were
filed). Then comment on each listed issue with the changed anchors, asking for a
re-audit before anyone implements it.

## 4. Draft one issue per candidate

Drafting is judgement: for each claim, decide which side has to move and write
the fix. Follow [references/drafting.md](references/drafting.md) exactly. It
gives the draft format, the resolution rules (`code`, `docs`, `blocked`,
`retire`) and how to rewrite an auditor's documentation-only `Fix:` line.
`retire` is for claims about a pull request rather than the product, such as
its description's wording, its gate counts or its author's revert checks.
They are listed for retirement, not filed.

- **Up to 15 candidates:** draft them yourself into `$W/drafts-0.json`.
- **More:** split `candidates.json` into batches of about 20
  (`python3 -I -c` with `json` and slicing, into `$W/batch-N.json`) and `spawn` one
  subagent per batch with `subagent_type: "general-purpose"` and `model:` the
  implementer tier (a lower-cost mid-tier coding model; pick its id once with
  `model_search`). Put the `spawn` calls in one message so they run in parallel;
  at most 3 run at once and the rest wait for a slot. A subagent can't read this
  skill's files, so first read `references/drafting.md` with `skills_read` and
  write it with `write_file` to `$S/drafting.md`. Give each `task`: the batch file
  path, the output path `$W/drafts-N.json`, the local checkout path (read only, no
  edits, no git commands that change anything), and the instruction to read
  `$S/drafting.md` (with the absolute path written out in full) and follow it.
  Ask for a reply of only the counts per resolution.
  Never let a subagent call `gh issue create` or the `file` command.

## 5. Check the drafts

1. Validate and preview every draft without filing:

   ```bash
   python3 -I $S/claims_to_issues.py file --repo "$REPO" --dry-run \
     --candidates "$W/candidates.json" --drafts "$W"/drafts-*.json \
     --issues "$W/issues.json" --results "$W/results.json"
   ```

   It refuses the whole set (exit 2) if any draft is malformed, names a claim that
   isn't a candidate, or appears twice. Fix the drafts and rerun.
2. Every candidate must have a draft. Compare the claim ids in the drafts with
   `candidates.json` and draft any that are missing.
3. **Read every `retire` draft yourself.** Its claim must be about a pull
   request (its text, or what its author ran or saw), not about what the product
   does now. If it states product behaviour, redraft it.
4. **Read every `docs` draft yourself.** Its `docs_justification` must show that no
   change to code, tests, configuration or scripts could make the claim true. If a
   code change could, switch it to `code`. If you can't tell, switch it to
   `blocked`.
5. Read a sample of the `code` drafts, at least one from each batch. Look for
   fixes that edit docs or restate the claim in disguise, and for doubt the
   drafter skipped over (the auditor says the difference is deliberate, or
   the claim contradicts a rule or another claim). Either one makes the draft
   `blocked`.
6. **Group drafts that share one fix.** When several drafts propose the same change
   (for example many claims that each want the same missing test helper, or the
   same check added to one script), one issue per claim would make the burndown open many PRs
   against the same files. Propose an umbrella issue to the user, with the count
   and the shared fix. If they agree, write a group definition and point the
   members at it, in `$W/groups.json` (format in
   [references/groups.md](references/groups.md)). Group members leave the
   individual flow; everything else is filed one per claim.
7. Look at one rendered body:
   `python3 -I $S/claims_to_issues.py render --repo "$REPO" --candidates
   "$W/candidates.json" --drafts "$W"/drafts-*.json --claim CLM-NNNN`
   (or `--claim group:SLUG` for an umbrella issue).

## 6. Confirm, then file

Issues are public and notify watchers. Unless the user already told you to file
without asking, ask once. Give the repository, how many issues of each verdict
and resolution there are, any umbrella issues and their member counts, and the ids
that will be `burndown-blocked`. Then file:

```bash
gh issue list -R "$REPO" --state all --limit 100000 \
  --json number,title,body,state,closedAt,url > "$W/issues.json"   # fresh copy
python3 -I $S/claims_to_issues.py file --repo "$REPO" \
  --candidates "$W/candidates.json" --drafts "$W"/drafts-*.json \
  --issues "$W/issues.json" --results "$W/results.json" --retire-out "$W/retire.json"
```

If you wrote `$W/groups.json`, add it after the drafts in both commands
(`--drafts "$W"/drafts-*.json "$W/groups.json"`).

The script creates the `accepted` and `burndown-blocked` labels if they're
missing. It skips any claim that the fresh issue list now covers. It records
each issue it files in `results.json`, so a rerun after a failure never files the
same claim twice. Every issue gets `accepted`, a `blocked` draft also gets
`burndown-blocked`, and the title starts `[CLM-NNNN]`. The body begins with
the hidden marker `<!-- claims-to-issues: CLM-NNNN -->`, so later runs see the
claim as covered.

An umbrella issue starts with `<!-- claims-to-issues: group SLUG -->` and lists its
members in a table, which names every claim id, so later runs see them as covered.
If an **open** issue already carries that group marker, the script appends the new
members to its table (`gh issue edit`) instead of filing another issue. Keep a
group's slug the same from run to run so this works.

If any issue fails to file (exit 1), read the error, fix the cause, and rerun the
same command.

## 7. Report

Report: the repository; the candidate count by verdict; the skip counts by
reason; the claims to retire (`pr-narrative` skips and `retire` drafts, from
`retire.json`), with an offer to retire them in the ledger through a PR (claims-mcp
`retire_claim` with each reason, then `claims-mcp verify`); the issues filed (`code` / `docs` / `blocked`), with links to the blocked
ones and their questions; and any failures. Mention that
`zidane-github-issue-burndown` works the `accepted` issues and skips
`burndown-blocked` until a person answers the question and removes the label.

## Mistakes to avoid

| Mistake | Instead |
|---|---|
| Filing "correct the PR description" or "re-run the gate" for a merged PR | That claim is about the PR, not the product. Draft it `retire`. |
| Copying an auditor's "Fix: reword the docs" line | Ask whether code could make the claim true; if so, that's the fix. If unsure, use `blocked`. |
| Filing one issue for a parent claim and more for its children | The script drops parents with failing children. Don't add them back. |
| Filing a `stale-rollup` parent | Its failing children were retired or fixed since its verdict. It needs a re-audit. |
| Skipping the recheck because the ledger "looks recent" | Code moves daily. Run step 3 every time. |
| Dozens of issues with the same fix | Offer one umbrella issue (step 5, item 6). |
| Filing again for a claim whose issue closed after its verdict | That claim needs a re-audit, not an issue. |
| Editing `claims.json` to retire or restate a claim | Out of scope. The issue's fix may say to re-audit the claim, through claims-mcp. |
| Filing before the user has seen the counts | Confirm first, unless they already said to file. |
