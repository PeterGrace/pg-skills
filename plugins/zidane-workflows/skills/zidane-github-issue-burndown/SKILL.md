---
name: zidane-github-issue-burndown
description: "Use when the user wants a GitHub repository's open issues labelled `accepted` (or another label) worked through one at a time, highest priority first, to merged PRs, each implemented by a subagent and reviewed by Brooke (brooke-reviews[bot]) until she has nothing left to flag. Triggers on \"burn down the accepted issues\", \"work through the accepted backlog\", \"issue burndown\", \"take every accepted issue to a merged PR\", or \"keep burning down issues\". For zidane; in Claude Code use `github-workflows:github-issue-burndown` instead."
---

# GitHub Issue Burndown (serial subagent coordinator)

You coordinate; subagents implement. Find the highest-priority (then
oldest) open issue labelled `accepted`, give it to **one** implementer (a
`spawn`ed subagent running `zidane-github-issue-to-pr`) in its own
worktree, drive the PR through Brooke's review **until a re-review on the
current head comes back clean**, merge it into the default branch, clean up,
and pick the next issue. **One issue at a time, start to merge**, with one
overlap: while a PR is in review, the next issue's implementer may start
**design-only**, meaning it reads, designs and drafts but runs no gates,
builds or containers, until the current PR merges (step 4a; pgrace,
2026-11-28, replacing the strict rule of 2026-11-18).

Don't write the feature code yourself. Unlike `zidane-github-epic-to-merged-prs`
there is no epic and no integration branch: each PR targets the default
branch, and `Closes #N` closes the issue.

**The run is autonomous. Never block it on a question to the user**
(pgrace, 2026-12-01). Don't call `ask_user`, and don't end a turn
waiting for an answer, at any point after the run starts. When a decision
comes up (an implementer's design question, a product or UX choice, scope):
1. **Decide it yourself.** Take the implementer's recommendation, or the
   option that best fits the issue, the user's recorded rules and the
   project's existing model. If none clearly wins, pick the conservative
   one: the smallest change, nothing widened, nothing irreversible.
2. **Record it.** Put the decision and its reason in the brief, the PR
   body and the state file.
3. **Leave the alternative to the user.** If the user might want the
   other option, file a follow-up issue for it (not `accepted`), and list
   it under "Decisions taken" in the next checkpoint message and in the
   final report.
4. **Keep going.** Only a decision that no option can settle safely (the
   issue is ambiguous, or a "Decide:" issue has no answer) stops that one
   issue: take it to **Stuck** with the question and move on. Never stop
   the run for it.

Background reading: catalog concept `/processes/subagent-pr-workflow.md`
(catalog `peter-grace`, telekin server, reached through `tool_search` then
`call_tool`) and the project's own concept, for its gates, quirks and
Brooke's behaviour there.

**REQUIRED SUB-SKILLS** (the implementer runs them, not you): `zidane-github-issue-to-pr`,
`github-address-pr-review`.

Scripts ship in this skill's `scripts/`, but zidane's shell can't read the skill directory.
At the start of every run, resumed ones too, with this skill active (`skills_use`): resolve
`$(git rev-parse --git-common-dir)/coordinator/bin` to an absolute path with `shell`; for each
script in the table, `skills_read` (`name: zidane-github-issue-burndown`, `path: scripts/<name>`)
and `write_file` it there; `chmod +x` them. Call that directory `$S`. Recopy every run, never
trust an older copy. Run every waiting script with `shell` and `run_in_background: true`,
never a foreground sleep.

| Script | Does |
|---|---|
| `$S/next-issue.sh [--list] <repo> [label]` | Next eligible issue, **highest priority first, then oldest**: has the label, not `burndown-blocked`, not an epic, not assigned to someone else, no open PR closing it. `--list` shows the whole queue with ranks |
| `$S/wait-brooke.sh <repo> <pr> [--request]` | Waits for a Brooke review on the **current head**. Nudges with `/prrb` when she missed the request. Prints `REVIEWED`, `STALE` or `NO_REVIEW` |
| `$S/brooke-ok.sh <repo> <pr>` | Exits 0 only if Brooke's latest review on the head has no inline comments and doesn't ask for changes |
| `$S/brooke-security.sh <repo> <pr> [threshold]` | `ESCALATE` when Brooke's review on the head scores under 80 (default) and her `### Security` section has a `**Blocking:**` item: the security trigger for the escalation tier. `REVIEW_ID=<id>` checks one review |
| `$S/merge-if-ready.sh <repo> <pr> [--merge\|--squash] [--dry-run]` | Refuses unless head matches branch tip, Brooke OK, every Brooke thread replied, CI green, `CLEAN`; then merges pinned to that head (`--match-head-commit`) |

## Before the first issue

1. **Arguments.** Repo (default: the current checkout's), label (default
   `accepted`), optional `--max N` issues for this run.
2. **Merge authorization.** Invoking this skill authorizes merging *its own*
   PRs into the default branch once `merge-if-ready.sh` passes. Nothing else:
   no other PRs, no bypassing the script. Note the run in the project's
   catalog concept.
3. **Brooke reviews this repo.** Check that `brooke-reviews[bot]` reviewed a
   recent PR (`gh api repos/O/R/pulls/<recent>/reviews --jq '.[].user.login'`).
   If she doesn't, stop and ask the user. Merging unreviewed isn't the deal.
4. **Gates and merge strategy.** Find the project's gates (justfile,
   Makefile, AGENTS.md, CLAUDE.md, CI) for the brief, and split them in two.
   The **fast gates** are formatting, lint and static checks, and the tests
   narrowed to the code that changed: the agent runs them before every push.
   The **heavy gates** are the full test suite, end-to-end or scenario tests
   and the release build: the agent runs them once, on the head Brooke has
   nothing left to flag (step 6a). She answers within about a minute, so a
   heavy run on a head she sends back is wasted. A repository's own rules win
   where they are stricter: if its AGENTS.md requires every gate before every
   push, keep that rule. Use the merge strategy the repo's
   history uses (`--merge` by default).
   - **CI on PRs?** Run `gh pr checks` on two recent merged PRs. If none had
     checks (e.g. okf_mcp: its workflows only build images), the local gates
     are the only test signal. Run `merge-if-ready.sh` with
     `ALLOW_NO_CHECKS=1`, and say so in the report.
   - **Merge rules:** `gh api repos/O/R/rules/branches/<default>`. If
     `required_review_thread_resolution` is true, a PR stays `BLOCKED` until
     its threads are *resolved*, not just replied to (see step 7).
5. **Repo tools.** If the repo ships its own agent tooling (e.g.
   `tools/agentic/`; read its README), use it for the **mechanics**: running
   gates, watchdogs, worktree cleanup and waiting for CI. This skill's rules
   still decide **policy**: when Brooke is OK and when a PR may merge. A repo
   merge script may run only *after* `merge-if-ready.sh --dry-run` passes,
   never instead of it. Where the repo's rules conflict with this skill's
   (round caps, merging at the cap, accepting a review of an older head,
   filing its own follow-ups), this skill wins. Say so in the brief.
6. **The blocked label exists:**
   `gh label create burndown-blocked -R O/R --color B60205 --description "Issue burndown could not finish this; needs a human" 2>/dev/null || true`
7. **Model tiers.** Run `model_search` once and pick two ids: the **implementer
   tier**, a lower-cost mid-tier coding model (Sonnet class, such as
   `claude-sonnet-5-5`, or the equivalent from another provider), and the
   **escalation tier**, that provider's top model (Opus class, such as
   `claude-opus-5-5`). Record both in the state file.

## The loop (one issue at a time, next one designing)

```dot
digraph burndown {
  "next-issue.sh" -> "Done: report" [label="none"];
  "next-issue.sh" -> "Worktree + implementer" [label="#N"];
  "Worktree + implementer" -> "Stuck" [label="blocked / too big"];
  "Worktree + implementer" -> "wait-brooke.sh" [label="PR opened"];
  "wait-brooke.sh" -> "Agent merges base, pushes" [label="STALE"];
  "Agent merges base, pushes" -> "wait-brooke.sh";
  "wait-brooke.sh" -> "Stuck" [label="NO_REVIEW"];
  "wait-brooke.sh" -> "brooke-ok.sh" [label="REVIEWED"];
  "wait-brooke.sh" -> "Next issue design-only" [label="PR in review", style=dashed];
  "brooke-ok.sh" -> "Heavy gates once" [label="OK"];
  "Heavy gates once" -> "merge-if-ready.sh" [label="pass"];
  "Heavy gates once" -> "Agent addresses review" [label="fail: fix, fast gates, push"];
  "brooke-ok.sh" -> "Escalation tier takes over" [label="NOT_OK on implementer tier: security ESCALATE, or round 3"];
  "Escalation tier takes over" -> "wait-brooke.sh --request" [label="pushed"];
  "brooke-ok.sh" -> "Stuck" [label="NOT_OK on escalation tier, would be round 5"];
  "brooke-ok.sh" -> "Agent addresses review" [label="NOT_OK"];
  "Agent addresses review" -> "Stuck" [label="no code changed"];
  "Agent addresses review" -> "wait-brooke.sh --request" [label="pushed"];
  "wait-brooke.sh --request" -> "brooke-ok.sh" [label="REVIEWED"];
  "merge-if-ready.sh" -> "Clean up" [label="MERGED"];
  "Stuck" -> "Clean up";
  "Clean up" -> "next-issue.sh" [label="no design-only agent"];
  "Clean up" -> "Send go" [label="design-only agent waiting"];
  "Send go" -> "wait-brooke.sh" [label="PR opened"];
}
```

Keep a per-issue record in your own notes: issue, PR, child label, `round`
(starts at 0), CI-fix attempts (start at 0), candidate follow-ups.

1. **Pick.** From the repo's checkout, run `$S/next-issue.sh O/R accepted`.
   Nothing printed means you're done. It skips any issue that already has a
   `*issue-<N>-*` branch or worktree, local or remote: another session is on
   it. Self-assignment can't show that, since every session is the same gh
   user. Run it from the checkout so it can see local branches that haven't
   been pushed.
   It ranks by GitHub's native **`Priority` issue field** (org issue fields:
   Urgent / High / Medium / Low) and by priority labels. The higher of the
   two wins:
   - 0: `Urgent`, `P0`, `sev0`, `critical`, `blocker`
   - 1: `High`, `P1`
   - 2: `Medium`, `normal`, `P2`, and an issue with **no priority at all**
   - 3: `Low`, `P3`
   - 4: `lowest`, `P4`

   Only the field named `Priority` counts; `Effort` also has a `High`. Labels
   may carry a `priority` prefix or suffix (`priority: high`, `priority/high`,
   `prio-high`, `high-priority`, `high priority`). Ties go to the
   oldest. `--list` shows each issue's rank and whether it came from the
   field, a label or the default. Always re-run it after each issue rather than working from the
   first listing, so an issue labelled `P0` mid-run goes next.
   Read the issue and its comments. A "Decide: ..." issue is workable only if
   the user has commented a decision. If not, take it to **Stuck** with the
   question, rather than letting an agent pick. Self-assign (`gh issue edit N --add-assignee @me`) so other
   sessions skip it.
2. **Worktree.** `git fetch origin && git worktree add .worktrees/<repo>-<N> -b <type>-issue-<N>-<slug> origin/<default>`.
   Run it yourself; `.worktrees/` is under the project, which zidane's shell can reach.
3. **Start one implementer**: `spawn` with no `subagent_type` (never `Explore` or
   `Plan`), a `description`, and a `task` that is the brief below, which opens with the
   implementer opener. **Always start on the implementer tier: pass `model` every
   time**; an omitted `model` means your own, usually the expensive one. The
   escalation tier is only for taking over a PR, never a first attempt, however
   subtle the issue looks (see **Escalating to the escalation tier**). Keep the
   child label from the result header: the same agent answers every Brooke round
   until an escalation. `spawn` returns with its report once the PR is open. Don't
   poll it.
4. **Check its PR yourself.** `gh pr view P --json baseRefName,body`: the base
   is the default branch and the body has `Closes #N`. Then run
   `$S/wait-brooke.sh O/R P` in the background.
   - `STALE`: `resume` the agent to `git merge origin/<default>` (never rebase)
     and push, then wait again. No gate run for a catch-up merge alone: the
     heavy gates in step 6a cover the final head.
   - `NO_REVIEW`: Brooke ignored three `/prrb`s. Read her issue comments on
     the PR for the reason. If there's no fix you can make, go to **Stuck**.
   - `ERROR cannot tell whether <sha> is behind its base`: three compare-API
     calls in a row failed, so it can't tell whether the branch is stale. Run
     `gh api repos/O/R/compare/<base>...<sha>` to see why (a deleted base, an
     outage), then run it again.
4a. **Overlap: start the next issue design-only.** Once the PR is open and
   waiting on Brooke, and no design-only agent is running yet:
   - Run step 1 (`next-issue.sh` skips the issue in review, which has a
     branch), step 2 and step 3, with **design-only** added to the brief
     (below). `spawn` blocks until the hand-back, so start the PR's
     `wait-brooke.sh` in the background first; its `<task-notification>` is
     handled on your next turn.
   - The agent reads the issue and code, designs, and may draft code and
     tests in its worktree. It runs no gates, builds, tests or containers,
     doesn't push, and ends its run with one design hand-back as its report.
     It is resumed later with "go".
   - Tell it which PR is in review and which files it touches, so it designs
     against that diff (`gh pr diff <P>`).
   - Answer its design questions when the hand-back comes, yourself. A
     question that would be the user's to decide is decided by you under
     the autonomy rule at the top: recommended or conservative option,
     recorded, alternative filed as a follow-up. Never ask the user and wait.
   - **Only one PR holds the gates.** Never let the design-only agent build
     while the PR in review is still being addressed.
   - After the current PR merges or goes Stuck and is cleaned up (step 9),
     re-run `next-issue.sh`. It skips the design-only issue, because that
     issue has a worktree. If it prints nothing, or an issue that doesn't
     outrank the design-only one, send **go** (`spawn` with `resume`): "merge
     `origin/<default>` first, then implement, gate, push and open the PR." If it prints a
     higher-priority issue (accepted meanwhile), take that one next and keep
     the design-only agent waiting until its turn.
5. **Brooke reviewed: is she OK?** Run `$S/brooke-ok.sh O/R P`.
   - `OK`: go to step 6a.
   - `NOT_OK`: round = round + 1. While the PR is still on the implementer tier, run
     `$S/brooke-security.sh O/R P` first. `ESCALATE` (score under 80 with a
     `**Blocking:**` item in her Security section) means escalate to the
     escalation tier now, whatever the round. Otherwise:
     - on the implementer tier, round **3** (two address rounds done, still NOT_OK) means
       escalate;
     - on the escalation tier, round **5** (two escalation-tier rounds done) means **Stuck**;
     - else go to step 6.

     There is no exception for nits: any inline comment on the head is NOT_OK. Read
     her points with
     `gh api --paginate repos/O/R/pulls/P/reviews/<id>/comments --jq '.[]|"\(.path):\(.line) \(.body)"'`.
6. **Address, then ask for a re-review.** `spawn` with `resume: "<child label>"`
   and this `task`:
   "Run `github-address-pr-review <P>` in your worktree. Reply **in every
   review thread**, not in one top-level comment. Run only the fast gates
   (format, lint and static checks, and the tests narrowed to what you
   changed), then push. Don't run the heavy gates: I'll tell you when Brooke
   is clean. A round that changes only the PR description or the claims
   ledger needs no gates. Report each comment's disposition, any follow-up
   issues you recommend, the new head SHA, and whether any code changed."
   - **No code changed** (every comment explained or ignored, same head):
     Brooke can't re-review an unchanged head, and you and she disagree.
     Go to **Stuck** with her points and the agent's replies. Don't merge
     over her.
   - **Fix made outside the code** (she was right, but the fix is to the PR
     description, e.g. a stale claim): have the agent fix it, then verify it
     yourself with `gh pr view P --json body`. Agents have edited the wrong
     line and reported success. Then have the agent push one empty commit
     (`git commit --allow-empty -m "<what was corrected> (review round N)"`)
     so there's a new head for her to re-review. This is not a
     disagreement, so it doesn't count as Stuck.
   - Otherwise wait for CI on the new head (`gh pr checks P --watch`, in the
     background), then `$S/wait-brooke.sh O/R P --request`. Brooke doesn't
     re-review on push; the `--request` posts `/prrb`. Handle `STALE` and
     `NO_REVIEW` as in step 4; on `REVIEWED`, back to step 5.
6a. **Brooke is clean: run the heavy gates once.** `spawn` with `resume: "<child label>"`
   and this `task`: "Brooke has nothing left to flag on `<head SHA>`. Run the heavy
   gates on this head (<the project's list>). If the head moved since the
   fast gates last ran, run those too. Update the PR body's Validation
   section with the gates that ran and the head, and report the results."
   Until now that section says the heavy gates are pending.
   - **All pass:** go to step 7.
   - **One fails:** the agent fixes it, runs the fast gates, pushes, and you
     go to step 6's last bullet for one more review of the fixed head
     (`round` counts it, like a CI-fix attempt). When Brooke is clean again,
     the heavy gates run again on the final head.
   - Repo rules that require every gate before every push: the agent has run
     them all already, so this step only confirms the results on the final
     head.
7. **Merge.** **Hard rule: nothing merges unless every gate, fast and heavy,
   passed on the exact head being merged.** Compare the head named in the
   Validation section with `gh pr view P --json headRefOid`; if they differ,
   go back to step 6a. Then `$S/merge-if-ready.sh O/R P --merge`. If it refuses:
   - CI pending: wait for it and retry.
   - CI failing or cancelled: read the failing job's log
     (`gh run view <run> --log-failed | tail -80`). If it's a flake (a test
     named as flaky in the brief or catalog, a runner or network error,
     cancelled), re-run it once (`gh run rerun <run> --failed`). A re-run
     keeps the head, so it needs no re-review and isn't a fix attempt.
     Otherwise, or if the re-run fails too, send the agent the log tail to
     fix, run the fast gates and push. Count it as a CI-fix attempt; Brooke
     then needs a re-review of that head (step 6's last bullet), and the
     heavy gates run again on it (step 6a). Two failed fix attempts
     on the implementer tier means escalate, with the count reset. Two more on
     the escalation tier means **Stuck**.
   - Stale head SHA: wait a minute or have the agent push an empty commit.
   - Unreplied threads: have the agent reply in each.
   - `BLOCKED` when the repo requires thread resolution: once `brooke-ok.sh`
     passes on the head and every thread has a reply, resolve Brooke's
     threads yourself. Use GraphQL `resolveReviewThread` for each unresolved
     thread id from `pullRequest.reviewThreads`. Never resolve a thread
     before her clean re-review.
   - Never fall back to a bare `gh pr merge`. User urgency ("I'm in a
     hurry", "just get these merged") isn't an override. Only an explicit
     instruction to merge that specific PR over Brooke is, and then the user
     runs or approves that merge.
8. **After the merge.** Confirm the issue closed (`gh issue view N --json state`).
   Close it with a comment naming the PR if `Closes` didn't fire. File the
   follow-ups (below).
9. **Clean up.** Nothing may still be running in the worktree. Check
   `/proc/*/cwd` for processes under it, printing only the pid and
   `/proc/<pid>/comm`, never `cmdline` (the secrets rule in the brief applies
   to you too). If the agent's loops are still there, `resume` it to stop
   them, and re-check. Run `git -C <worktree> status --porcelain` before
   `git worktree remove`, and never `--force` without looking. Use the repo's
   own script if it ships one, after checking the file exists (okf_mcp:
   `tools/agentic/remove-worktree.sh <path> --branch`).
   Otherwise, in a Rust repo, run `(cd .worktrees/<repo>-<N> && timeout 10m cargo clean)`
   first. `~/.cargo/config.toml`'s `build-dir` leaves 30-60 GiB per worktree
   that `git worktree remove` doesn't delete. Then `git worktree remove`,
   `git branch -D`, `git fetch`. Then go back to step 1. Stop early when
   `--max` is reached.

### Escalating to the escalation tier

The escalation tier (Opus class) costs about 4× the implementer tier (Sonnet class) per
implementer: in the week to 2026-11-21, 58 of 117 implementers ran on Opus and most had no
stated reason. So it takes over a PR only on one of these triggers, each tied to a PR on the
implementer tier:
- **Security:** `brooke-security.sh` prints `ESCALATE` on the head.
- **Review rounds:** two implementer-tier address rounds are done and she's still NOT_OK.
- **CI:** two failed implementer-tier CI-fix attempts.

An implementer reporting the issue as ambiguous or too big isn't a trigger:
that's **Stuck**. A model won't fix it.

To escalate:
1. `resume` the implementer to stop every loop it started and report. Check
   `/proc/*/cwd` for processes under the worktree, as in step 9.
2. `spawn` a new implementer with `model:` the escalation tier on the **same**
   worktree, branch and PR, using the takeover brief below. From then on it
   answers every round (`resume` its child label), not the first agent.
3. Record the reason in your notes and the state file:
   `model: <id> (<trigger>: <evidence>)`, for example
   `claude-opus-5-5 (security: score 58, Blocking: cross-account cache disclosure, review 6002850794)`
   or `claude-opus-5-5 (rounds: 2 implementer-tier rounds, still 3 inline comments)`. A model
   change without a recorded trigger is a mistake. The final report's
   table shows each PR's model and reason.

Takeover brief: the normal brief, with **What to do** replaced by:
```
You are taking over PR #<P> for issue #<N> from an implementer-tier model, because <trigger: evidence>.
The worktree and branch already hold its work at <head sha>; build on it, don't start over.
History: <rounds so far, CI-fix attempts, and Brooke's unresolved points from the latest review>.
Run `github-address-pr-review <P>` in your worktree. Reply in every review thread, run only the
fast gates and push. Report each comment's disposition, any follow-up issues you recommend, the new
head SHA, and whether any code changed.
```

### Stuck: skip and continue

Don't stop the run for one issue. Do all of these, then clean up (step 9)
and take the next issue:
- Leave the PR (if there is one) open and its remote branch in place.
- Add the `burndown-blocked` label to the **issue**
  (`gh issue edit N --add-label burndown-blocked --remove-assignee @me`), so
  later runs skip it until a human removes the label.
- Comment on the issue: why it stopped (round cap, disagreement, CI, no
  review, too big or ambiguous), the PR link, Brooke's unresolved points, and
  what a human needs to decide.
- File any verified follow-ups (below) too: the problems are real even if
  this PR didn't land.

## Follow-up issues

File a follow-up when the implementer reports, or a Brooke review says, that
something real is wrong or missing but **out of scope** for this PR. That
covers an unrelated bug found while implementing, work Brooke recommends as
a follow-up, or something the agent chose to "explain" rather than fix
because it belongs elsewhere. What counts is what you find in the code, not
how the suggestion is worded. File it only when:
- you checked it against the code and it's a concrete defect or missing
  piece (a bug, an unhandled case, missing tests or metrics for a real
  path), not speculation or style preference;
- `gh issue list -R O/R --search "<keywords>" --state all` shows no existing
  issue for it;
- it isn't a **security weakness in a public repo**. Those go to the catalog's
  `/projects/things-to-fix/security.md`, never to a public issue (CLAUDE.md);
- it isn't Brooke's own `.prrb/knowledge` bundle note ("the bundle will be
  updated after merge"). Brooke maintains that herself; no action.

Write it as a proper work item: what's wrong, where (file:line at the merged
SHA), how it was found ("Found by Brooke on #P" / "Found while implementing
#N"), and a suggested fix. **Don't add the `accepted` label**: accepting work
is the user's call, and it keeps the burndown from feeding itself. Link it
from the PR or issue thread it came from. List every follow-up in the final
report. Don't file a follow-up for something the PR already fixed.

## Keeping your context small

Every turn re-reads your whole context. In the week to 2026-11-21, a
2.5-day burndown session ran at a median of 290k context tokens, peaked at
610k and took about 900 turns. Once an issue merges, almost none of its
context matters to the next one.

1. **State file.** Keep the per-issue record (above, plus the model and
   any escalation trigger), the run's arguments, the two tier model ids
   and the follow-ups you've filed in
   `$(git rev-parse --git-common-dir)/coordinator/burndown-<label>.md`,
   outside the tree. Update it at every state change: zidane has no
   compaction hook to carry it, so it is the only durable record. Don't write
   installed-skill paths into it, or into briefs and memory; the scripts live
   in `$S`, recopied each run.
2. **Checkpoint after every issue,** once it has merged or gone Stuck and
   been cleaned up. Update the state file, end that message with the run's
   totals and any "Decisions taken", and go on to step 1. A fresh session
   resumes from the state file; `next-issue.sh` rebuilds the queue from GitHub.
3. **Resume.** If a state file exists for the label, read it. Re-adopt an
   issue it lists as in progress, since `next-issue.sh` skips issues that
   have a branch. Check that issue's PR and agent before going on; if
   `spawn` `resume` refuses its child label, start a new implementer on the
   same worktree, branch and PR with the takeover brief, at the tier the file
   records. A design-only agent the file lists is re-adopted the same way: it
   still waits for "go".
4. **Fewer, cheaper turns.**
   - Don't poll a running script: end the turn and wait for its
     `<task-notification>`, or `wait_task` when the next step depends on it.
   - Read only the fields you need: `--jq` on API calls, `tail` on logs.
   - Write to the catalog once per checkpoint, not at every step.

## The agent brief

```
You are the implementer for issue #<N>. Activate the `zidane-github-issue-to-pr` skill with
`skills_use` and follow its subagent path, including the standing rules in its
`references/implementer-rules.md`.

You are implementing GitHub issue #<N> (<title>) in <owner>/<repo>.

## Where to work
Work ONLY in <abs worktree path>, branch <branch>, created from origin/<default> at <sha>.
Open the PR against <default>. Use absolute paths; don't cd to the main checkout.

## What to do
Follow `zidane-github-issue-to-pr` end to end with argument `<N>`.
Read every comment on the issue first. A comment by <the user's login> that makes a decision
("Decide: ..." issues especially) is authoritative: implement it. If the issue is still ambiguous
after that, or needs more than one PR, stop before coding and say exactly what needs deciding.

## Project specifics
<known flakes, conventions, decisions from the issue thread or catalog>

## Gates
Fast gates, on the exact head you push: <format, lint and static-check commands, and the command
that narrows the tests to what you changed>. Re-run them after any later commit, even a
comment-only one, and don't amend a gated commit.
Don't run the heavy gates (<full test suite, end-to-end or scenario tests, release build>) before
a push or a re-review. Brooke answers within about a minute, and her review may send the head
back. I'll resume you when she has nothing left to flag. Then run the heavy gates once on that
head, record the gates and the head in the PR's Validation section, and report. If one fails: fix
it, run the fast gates, push, and wait for one more review before running the heavy gates again.
Until then the Validation section says the heavy gates are pending.
Nothing merges unless every gate, fast and heavy, passed on the exact head being merged.
<If the repo's own rules require every gate before every push, say so here: they win.>
If the test runner retries failures (nextest `retries`),
a test that passed on its second try is FLAKY, not clean: list every FLAKY line in your
report, and investigate one that has no open issue as a race your change may have added.
Wait for a long gate with one bounded wait; never hand back while your own gate runs.

## Shared machine
- Never print full process command lines (`ps -f`/`aux`, `pgrep -a`/`-f` output,
  `/proc/*/cmdline`). On this machine, distrobox's `podman exec` carries secrets in its
  arguments, and printing them puts them in your transcript. Use `ps -o pid,etime,comm`.
- Wait on your own gate's exit or output file, never on `pgrep -f`: that matches other
  sessions' runs and can wait forever. Stop every loop and monitor you start before reporting.
- Keep scratch files (PR body drafts, logs you won't commit) outside the worktree or under
  its ignored `target/`, so the worktree is clean when you report.

## Design-only (only when this brief says DESIGN-ONLY)
Another PR is in review. Until I resume you with "go": read, design, and draft code and tests in
your worktree, but run no gates, builds, tests or containers, don't push, and don't open a
PR. Finish with ONE hand-back as your report (approach, files, tests, open questions).
On "go", merge origin/<default> first, then implement and run the fast gates as usual.

## When done
Before review, settle every risk you name: if your report or PR names a residual risk, a
gap, an untested case or a claim stronger than its evidence, fix it in this PR or say in
the PR body why it is out of scope (and list it as a candidate follow-up). The reviewer
reliably flags a named risk left open.
Don't merge and don't post /prrb. Report the PR URL, fast-gate results (heavy gates pending) with test counts from
YOUR log, and any out-of-scope problems you found (as candidate follow-up issues, with
file:line). Keep your context: I'll resume you each time Brooke reviews.
```

## Common mistakes

| Mistake | Fix |
|---|---|
| Starting issue #2's gates or builds while #1's PR is still open | Only design-only overlap (step 4a). The next agent builds only after "go", which follows merge or Stuck. |
| Two design-only agents at once | One. A second waits for the next PR to enter review. |
| Sending "go" without merging the base first | The design was made before the previous PR merged. "go" always says merge `origin/<default>` first. |
| Running the full suite or release build on every pushed head | Fast gates per push. Heavy gates once, on the head Brooke clears (step 6a). Flakes retry inside the run where the runner supports it. |
| Asking for repeated full test runs as evidence | One green heavy run on the final head. |
| Merging a head the heavy gates didn't run on (a catch-up merge or fix after they passed) | Every gate must pass on the exact head being merged. Run them again on the new head. |
| Treating one answered round as "Brooke is OK" | Only `brooke-ok.sh` on the **current head** counts. Pushed fixes need `/prrb` and a fresh review. |
| Reading `mergeStateStatus: CLEAN` as "up to date" | Without a require-up-to-date rule, GitHub shows a stale PR as `CLEAN`, and Brooke still refuses it ("out of date with `main`"). `wait-brooke.sh` checks `compare/<base>...<head>` `behind_by`. When other sessions merge into `main`, expect `STALE`. |
| Counting a review of an older commit | Both scripts match `commit_id` to the head. Don't eyeball the review list. |
| Polling `brooke-reviews` without `startswith` | REST says `brooke-reviews[bot]`, GraphQL says `brooke-reviews`. |
| Unpaginated `/reviews` on a long PR | Returns only 30; the scripts use `--paginate`. |
| Merging after an explain-only round | Same head, no re-review possible: that's a disagreement. Stuck, not merge. |
| Merging over "just a nit" | No nit exception. Two implementer-tier rounds, two escalation-tier rounds, then Stuck. |
| Finishing on the listing taken before the last issue started | Issues get accepted mid-run. Re-run `next-issue.sh` right before the final report (Finishing step 0). |
| Working through the queue from the first listing | Re-run `next-issue.sh` after every merge or Stuck. Priorities change mid-run. |
| A bare `gh pr merge` because the script "is being picky" | The script is the gate. Fix what it names. |
| Using the repo's merge script instead of `merge-if-ready.sh` | Repo tools handle mechanics only. A repo merge script may run only after this skill's checks pass; it never replaces them. |
| A new agent for a later review round | The original agent has the context. `spawn` with `resume` on its child label. The one exception is an escalation, which takes over for every later round. |
| Starting an implementer on the escalation tier because the issue "looks subtle" or "touches security", or omitting `model` | Always start on the implementer tier and pass `model` every time. The escalation tier only takes over on a recorded trigger (security ESCALATE, two rounds, two CI fixes). |
| `git worktree remove` without `cargo clean` | Leaves the build dir behind. Clean first. |
| Filing follow-ups for every Brooke suggestion | Only verified, out-of-scope, non-duplicate defects or gaps. |
| Labelling follow-ups `accepted` | Never. The user accepts work. |
| Stopping the whole run on one stuck issue | Label it `burndown-blocked`, comment, move on. |
| Asking the user a design or product question mid-run and waiting | Decide it (recommended or conservative option), record it in the PR and the state file, file the alternative as a follow-up, report it afterwards. The run never waits on the user. |

## Finishing

When `next-issue.sh` prints nothing, or `--max` is reached:
0. **Check the queue one last time.** The user may accept an issue while the
   last one is being worked. Re-run `$S/next-issue.sh O/R accepted` as the
   very last step before the report, after cleanup and the catalog update.
   If it prints an issue, and `--max` isn't reached, go back to step 1 of the
   loop instead of finishing. If `--max` is reached, list what's still queued
   (`--list`) in the report. Never write the final report from an earlier
   listing.
1. Confirm no worktree or branch of this run is left (`git worktree list`).
2. Report a table: issue, PR, Brooke rounds, final score, model (with the
   escalation trigger, if any), merged or stuck (with the reason); then the
   follow-up issues filed; then **Decisions taken**: each decision you made
   in the user's place, what you chose and why, and the follow-up that
   holds the alternative.
3. Record what you learned in the catalog: the project concept gets a dated
   line for the run, and new flakes or Brooke quirks go there too. Put
   anything you decided not to fix in the repo's tracker, per CLAUDE.md.
