---
name: zidane-github-epic-to-merged-prs
description: "Use when a GitHub epic, milestone or plan is broken into several sub-issues and the user wants them carried through to merged PRs by subagents, one issue each in its own worktree, with each PR reviewed by a person or review bot, the review answered, and the PR merged into a milestone integration branch that lands on main in one final merge. Triggers on \"run the sub-issues with subagents\", \"execute epic N\", \"work through milestone N's issues\", \"fan out the issues\", \"take each sub-issue to a PR\", or \"keep going the way we did before\" after this flow has been used. For zidane; in Claude Code use `github-workflows:github-epic-to-merged-prs` instead."
---

# GitHub Epic → Merged PRs (subagent coordinator)

You coordinate and the subagents implement. Each sub-issue gets its own
subagent, its own git worktree and its own PR. The PRs merge into a
**milestone integration branch**, not `main`; `main` gets the whole milestone
in one final merge once it is complete, so `main` stays free for production
hotfixes in the meantime. Your job is to choose
what runs next, write each agent's brief, watch for reviews and CI, tell the
agent to answer its review, merge and clean up. Don't write the feature code
yourself.

The canonical write-up is the catalog concept `/processes/subagent-pr-workflow.md`
in catalog `peter-grace` on the Telekin server (reach it with `tool_search`, then
`call_tool`). Read it, along with the project's own concept
(for its reviewer bot, gates and quirks), before starting.

**REQUIRED SUB-SKILLS** (the agents run them, not you): `zidane-github-issue-to-pr`,
`github-address-pr-review`. Upstream of this skill: a checked-in plan, then
`github-issue-to-subissues` on the epic, which needs the user's acceptance.

## Before the first agent

1. **The issues exist.** Run `gh api repos/{owner}/{repo}/issues/<epic>/sub_issues`
   and, for each issue, `.../issues/<N>/dependencies/blocked_by`. If there are
   no sub-issues, run `github-issue-to-subissues` first.
2. **The reviewer.** Find out who reviews: from the project's catalog concept,
   or from `gh api .../pulls/<recent>/reviews --jq '.[].user.login'` on a
   recently merged PR. Bots log in with a `[bot]` suffix, for example
   `brooke-reviews[bot]`, so match with `startswith(...)`. If there's no
   reviewer, ask the user whether to merge without a review.
3. **Merge authorization.** Merge only if the user has explicitly said you
   may merge in this project. Record the conditions they gave in the catalog
   and in memory. If they haven't, don't merge: run the flow up to "review
   addressed, CI green", then report each PR as ready for them to merge.
   A standing merge authorization covers sub-issue PRs into the milestone
   branch. The final merge into `main` needs the user's go-ahead at that time,
   unless they've said explicitly that the standing authorization covers it.
4. **The gates.** Find the project's gates in its justfile, Makefile,
   AGENTS.md, CLAUDE.md or CI, and split them in two:
   - **Fast gates:** formatting, lint and static checks (clippy, policy
     lints), and the tests narrowed to the code that changed. Every agent
     runs these before each push.
   - **Heavy gates:** the full test suite, end-to-end or scenario tests, and
     the release build. They run once per PR, on the head the reviewer has
     nothing left to flag. Never on an intermediate head: a review answers
     within about a minute, so a heavy run on a head that the review sends
     back is wasted.

   A repository's own rules win where they are stricter. If its AGENTS.md or
   your brief requires every gate before every push, keep that rule.
5. **The milestone branch.** Name it `milestone/<epic>-<slug>`. If the epic
   or the catalog already names one, reuse it. Otherwise cut it from
   `origin/main` after the plan PR has merged, and push it:
   ```bash
   git fetch origin && git push origin origin/main:refs/heads/milestone/<epic>-<slug>
   ```
   Put its name in a comment on the epic, and in every brief.
6. **CI and the reviewer cover PRs into it.** Check that CI runs on pull
   requests into a non-default base: in `.github/workflows/*.yml`, an
   `on.pull_request.branches` filter listing only `main` skips them. Also
   check that the reviewer bot reviews PRs whose base isn't the default
   branch (the project's catalog concept, or the first PR's reviews). If
   either doesn't, stop and ask the user: changing CI config is a repo
   change, and merging unreviewed or untested isn't the deal. Note any
   branch protection on `main` that the final merge must satisfy.
7. **The scripts.** zidane's shell can't read this skill's directory. At the
   start of every run, and again when you resume one, copy each script with
   `skills_read` (this skill, `scripts/<name>`) and `write_file` to
   `$S/<name>`, then `chmod +x` them. Recopy every time rather than trusting an
   older copy.
   ```bash
   S=$(git rev-parse --path-format=absolute --git-common-dir)/coordinator/bin
   mkdir -p "$S"   # then write wait-brooke.sh and brooke-security.sh into it
   chmod +x "$S"/wait-brooke.sh "$S"/brooke-security.sh
   ```
   Run them with `shell`, in the background for the waiting ones.
8. **The model tiers.** Run `model_search` once. Pick the **implementer
   tier**: a lower-cost mid-tier coding model (Sonnet class, or the equivalent
   from another provider). Pick the **escalation tier**: the top-tier model of
   the same provider (Opus class, or that provider's flagship). Record both ids
   in the state file. An omitted `model` makes a `spawn`ed agent inherit yours,
   usually the expensive one, so pass `model` on every implementer.

## The loop

Repeat until every sub-issue is merged into the milestone branch. Below,
`<M>` is the milestone branch.

1. **Pick the ready issues.** An issue is ready when all its blockers have
   merged. Start them in parallel only if they touch different files.
   Serialize the ones that would conflict; the plan's Files lists tell you
   which.
2. **Create a worktree.** Run
   `git worktree add .worktrees/<repo>-<N> -b <type>-issue-<N>-<slug> origin/<M>`
   after a `git fetch`. Never reuse another agent's worktree. Keep worktrees
   under the project (`.worktrees/`) or under `/var/lib/zidane/machine/worktrees`:
   zidane's shell reaches nothing else.
3. **Start the implementer** with the brief below: `spawn` with no
   `subagent_type`, `model:` the implementer tier, a `description`, and the
   brief as `task`. Never start an implementer as `Explore` or `Plan`. The
   brief opens by telling the agent to run `zidane-github-issue-to-pr`, whose
   `references/implementer-rules.md` holds the standing rules: the workflow,
   worktree and git discipline, gates, shared-machine hygiene, never merging,
   attribution and the report format. **Always start on the implementer tier:
   pass `model` every time.** The plan and the gates carry most of the
   judgment. The escalation tier is only for taking over a PR, never a first
   attempt, however subtle the sub-issue looks. In the week to 2026-11-21, 58
   of 117 implementers ran on the escalation tier at about 4× the cost, most
   with no stated reason. See **Escalating to the escalation tier**.
   `spawn` returns when the implementer has opened its PR and reported. To
   run several, put their `spawn` calls in one message: at most 3 run at once,
   the rest wait for a slot. Record each one's child label (`child-N`, in the
   result header) in the state file. To tell an implementer anything later,
   including to answer its review, `spawn` with `resume: "<child label>"` and
   the instruction as `task`: the same implementer must answer the review.
4. **Watch the review** in a background shell (`run_in_background: true`),
   never a foreground sleep. Use the first of these that exists, and write
   your own loop only when none does:
   1. **The repo's watcher.** If the repo ships agent tooling (okf_mcp:
      `tools/agentic/watch-review.sh <P>`), use it, and act on its exit code
      (re-trigger, stale branch, round cap, timeout). Don't write a loop to
      do its job: these repos have a hook that refuses one. Their other
      scripts work the same way: `gate.sh` for gates, `merge-reviewed.sh`
      for merges.
   2. **This skill's watcher**, for a Brooke review:
      `$S/wait-brooke.sh O/R P`
      (add `--request` after a push). It waits for a review on the current
      head, re-triggers on its own, and exits `NO_REVIEW` or `STALE` instead
      of waiting forever.
   3. **Your own loop, as a last resort.** Only when the repo has no watcher
      and the reviewer isn't Brooke. Give it a deadline and make it say so
      when the deadline passes:
      ```bash
      HEAD_SHA=$(gh api repos/O/R/pulls/P --jq .head.sha) && [ -n "$HEAD_SHA" ] \
        || { echo "ERROR could not read the head of P"; exit 1; }
      end=$(( $(date +%s) + 600 ))
      until [ -n "$(gh api --paginate repos/O/R/pulls/P/reviews --jq ".[]|select((.user.login|startswith(\"REVIEWER\")) and .commit_id==\"$HEAD_SHA\")|.id")" ]; do
        [ "$(date +%s)" -ge "$end" ] && { echo "NO_REVIEW P after 10 min"; exit 2; }
        sleep 60
      done; echo "reviewed P"
      ```
      Match the current head's SHA, not any review: an earlier round's
      review would end the wait at once. Read every page (`--paginate`):
      GitHub returns 30 reviews per page, so on a long-running PR the
      current head's review can be on a later page. The `--jq` filter runs
      once per page and prints one id per match, so test whether it printed
      anything. Don't count per page, and don't use `--slurp`, which `gh`
      refuses alongside `--jq`. When it exits `NO_REVIEW`, go to
      step 5 straight away. Your next wake-up is the watcher exiting (the
      `<task-notification>`, or `wait_task` when your next step depends on
      it), so a watcher without a deadline can leave the whole run waiting
      for hours.
5. **If no review arrives,** first read the reviewer's *issue comments* on the
   PR. Bots often explain a skip there, for example "out of date with main".
   - If the branch is stale, resume the PR's implementer to `git merge origin/<M>`
     (never rebase or force-push), re-run the fast gates and push.
   - If the bot has a re-trigger command, use it. Brooke's is `/prrb`, when
     there's no eyes reaction after about 60 s.
6. **When the review lands,** check the escalation triggers first, while
   the PR is still on the implementer tier (see **Escalating to the escalation
   tier**). For a Brooke review, run
   `$S/brooke-security.sh O/R P`.
   Unless a trigger fires, resume the same implementer with this `task`:
   "Run `github-address-pr-review <P>` in your worktree, run only the fast
   gates, push, request the re-review, and report each comment's disposition
   and the new head SHA. Don't run the heavy gates."
   Count the address rounds per PR in the state file. Repeat until the
   reviewer has nothing left to flag.
7. **When the reviewer is clean, run the heavy gates once.** Resume the
   same implementer with this `task`: "The review of `<head SHA>` is clean. Run the heavy gates on
   this head (<the project's list>), update the PR body's Validation section
   with the gates that ran and the head, and report the results." Before
   this the Validation section says the heavy gates are pending.
   - If a heavy gate fails, the agent fixes it, runs the fast gates, pushes
     and requests one more review of the fixed head. When that review is
     clean, the heavy gates run again on the final head.
   - A catch-up merge of `origin/<M>` after the heavy gates ran makes a new
     head: the heavy gates run again on it.
8. **Before merging, check the conditions yourself.** **Hard rule: nothing
   merges unless every gate, fast and heavy, passed on the exact head being
   merged.** Read the Validation section and compare the head it names with
   `gh pr view P --json headRefOid`. Then check:
   - the PR's base is `<M>` (`gh pr view P --json baseRefName`), not `main`;
   - every gate passed on the current head, as above;
   - CI is green on the *new* head: `gh pr checks P`;
   - the review exists, and it is the review of the current head;
   - replies were posted;
   - `mergeStateStatus` is clean.

   If all hold, run `gh pr merge P --merge`, or use the strategy the repo's
   history uses.
9. **Close the sub-issue yourself.** `Closes #N` only fires on a merge into
   the default branch, so run
   `gh issue close N --reason completed --comment "Merged into <M> by #P; reaches main with the milestone merge."`
   The blocked-by edges count it as done from then on.
10. **Clean up.** First delete the worktree's build output. Then remove the
   worktree, delete the local branch and fetch. Re-check which issues are now
   unblocked.
   - If the repo ships its own script for this, use it, after checking the
     file exists. okf_mcp's is `tools/agentic/remove-worktree.sh <path>
     --branch --base origin/<M>` (issue #549). Without `--base origin/<M>`
     it refuses to delete a branch that has merged into `<M>` but not yet
     into `main`.
   - Otherwise, in a Rust repo (a `Cargo.toml` at the worktree root), run
     `cargo clean` in the worktree before `git worktree remove`:
     ```bash
     (cd .worktrees/<repo>-<N> && timeout 10m cargo clean)
     git worktree remove .worktrees/<repo>-<N>
     ```
     `~/.cargo/config.toml` sets a `build-dir` outside the checkout, one
     hashed directory per worktree, and `git worktree remove` leaves it
     behind. On okf_mcp epic #507 each agent worktree left 30-47 GiB, and
     the disk filled twice in a day. `cargo clean` deletes that build
     directory as well as `target/`.
   - Don't clean while the agent or anything else is still running in
     that worktree.

### Escalating to the escalation tier

The escalation tier takes over a PR from its implementer-tier agent only on
one of these triggers:
- **Security:** the reviewer marks a security problem blocking and sinks
  the score. For Brooke, `brooke-security.sh` prints `ESCALATE`: a score
  under 80 with a `**Blocking:**` item in her `### Security` section.
- **Review rounds:** two address rounds on the implementer tier are done and
  the review on the new head still has blocking or inline comments.
- **CI:** the agent has failed twice to get CI or the gates green on its
  own changes, not on a known flake.

An agent reporting the sub-issue as ambiguous or as conflicting with the
plan isn't a trigger. Take that to the user.

To escalate:
1. Make sure the previous implementer has finished and left no loop running:
   resume it with "stop every loop you started and report" if it did. Check
   that nothing still runs in the worktree.
2. Start a new implementer (`spawn` as in step 3) with `model:` the escalation
   tier on the **same** worktree, branch and PR. Its brief is the normal one
   with, right after the opener: the PR and head SHA it takes over, the
   trigger and its evidence, the rounds so far and the reviewer's unresolved
   points, then "run `github-address-pr-review <P>`, build on the existing
   work, don't start over". Record its child label: it answers every later
   round.
3. Record `model: <id> (<trigger>: <evidence>)` in the state file and in
   your report, for example
   `claude-opus-5-5 (security: score 58, Blocking: cross-account cache disclosure)`.
   A model change without a recorded trigger is a mistake.

If the escalation tier has done two address rounds and the review is still
blocking, stop on that PR. Report it to the user with the reviewer's points,
and carry on with the other sub-issues.

When `<M>` moves under an open PR because another PR merged, resume that PR's
implementer to merge `origin/<M>` before its review, or right after it.

**When `main` moves** (a hotfix landed), bring it into `<M>` soon, so the
final merge stays small and the milestone is tested against production code.
Don't push a merge straight to `<M>`. Open a sync PR:
```bash
git worktree add .worktrees/<repo>-sync-<date> -b sync-main-into-<M>-<date> origin/<M>
git -C .worktrees/<repo>-sync-<date> merge origin/main   # never rebase
```
Push it and open a PR into `<M>`. If the merge was clean, merge the PR once CI
is green, without a review: its code was already reviewed on `main`. The hard
rule from step 8 still holds: every gate, fast and heavy, must have passed on
the sync PR's head. If you
had to resolve conflicts, request a review as for any PR. Then have the
implementers of open PRs merge `origin/<M>`.

## Keeping your context small

Every turn re-reads your whole context. In the week to 2026-11-21,
coordinator sessions ran at a median of 430k context tokens, peaked near
900k, and took 400-900 turns per epic. The coordinator alone was 20-50% of
a run's tokens.

1. **State file.** Keep the run's state in
   `$(git rev-parse --git-common-dir)/coordinator/epic-<epic>.md`, outside the
   tree. zidane has no hook that feeds it into a compaction, so it is the only
   durable record: a fresh session carries on from this file. Record the
   milestone branch, reviewer, gates, merge authorization, the two model tier
   ids and one line per sub-issue: status, worktree, branch, PR, child label,
   model, review round and next action. Update it at every state change:
   agent started, PR opened, review landed, merged, cleaned up. Don't copy
   `$S/...` into briefs or memory as an absolute path to run later: recopy the
   scripts and take `$S` afresh each run.
2. **Checkpoint.** Update the state file at each of these points:
   - when planning or brainstorming ends, before the first agent starts;
   - after every third merge into `<M>`;
   - before `github-epic-close-out`.
3. **Resume.** If a state file exists for the epic, or you're invoked with
   `--resume`, read it and recopy the scripts (step 7 of **Before the first
   agent**). Check it against GitHub (`gh pr list --base <M>` and
   the sub-issues' states) and the running agents, then carry on from there.
   Skip the other pre-flight checks the file already records. If a recorded
   child label can't be resumed, start a fresh implementer on the same
   worktree, branch and PR as in an escalation takeover, on the same tier, and
   don't count it as an escalation.
4. **Fewer, cheaper turns.**
   - Use one background watcher per PR that waits for the review, then for
     CI, and prints one line. Don't run separate watchers and spot checks.
   - Don't check on a running agent or watcher. You're notified when it
     finishes.
   - Read only the fields you need: `--jq` on API calls, `tail` on logs,
     review comments as `path:line body`.
   - Batch catalog updates into one changeset per checkpoint, not one per PR.

## The agent brief

Each agent knows only its `task` and the skills it activates. The
`zidane-github-issue-to-pr` rules cover the standing rules, so the brief holds
what's specific to this issue. Repeat a standing rule only to override it.
Use these sections:

```
You are the implementer for issue #<N>. Activate the `zidane-github-issue-to-pr` skill with `skills_use` and follow its subagent path, including the standing rules in its `references/implementer-rules.md`.

Issue #<N> (<title>) in <owner>/<repo>.

## Where to work
Work ONLY in <abs worktree path>, branch <branch>, created from origin/<M> at <sha>.
Base branch: <M> (the milestone integration branch). Open the PR with --base <M>, never main,
and use origin/<M> wherever a skill says origin/main or the default branch.
That base includes: <merged sibling issues>. Use absolute paths; don't cd to the main checkout.

## Project specifics
- The plan <path> is authoritative; this issue is Task <k>. If the code has to differ,
  correct the plan in the same PR with a dated "> **Corrected (issue #<N>).**" note.
- <changelog convention, known flakes and how to recognise them, decisions to honour>

## Parallel work
<other open PRs and the files they touch>

## Gates
Fast gates, before every push: <format, lint and static-check commands, and
the command that narrows the tests to what you changed>. Don't run the heavy
gates (<full test suite, end-to-end or scenario tests, release build>) before
a push or a re-review. I'll resume you when the reviewer has nothing left to
flag; run the heavy gates once then, on that head, and record the head in the
PR's Validation section. If one fails: fix it, run the fast gates, push, and
wait for one more review before running the heavy gates again. Nothing merges
unless every gate passed on the exact head being merged.
<If the repo's own rules require every gate before every push, say so here
and they win.>

## When done
<commit trailer and PR attribution lines>. Report the PR URL, gate results (fast gates now, heavy gates pending) with
test counts from YOUR log, and plan divergences. I'll resume you to run
`github-address-pr-review` once <reviewer> has reviewed.
```

The standing rules reach the agent through its own `skills_use` of
`zidane-github-issue-to-pr`, so don't paste them into the brief. If you hand
an agent any other skill reference file, it can't read your skill files either:
`skills_read` it and paste the text into the `task`, or write it to a file under
the project and name that absolute path.

## Common mistakes

| Mistake | Fix |
|---|---|
| Polling for login `reviewer` when the API says `reviewer[bot]` | Match with `startswith`. Check the login on one real review first. |
| Treating "no review" as a lost webhook | Read the bot's issue comments: a stale branch is the usual cause. |
| Agents sharing a log directory and reporting each other's counts | Keep logs per worktree, and take counts from the agent's own log. |
| An agent's `pkill -f <binary>` killing other agents' test servers | Kill by PID only. It is a standing rule of the implementer; repeat it in the brief if you doubt the rule was loaded. |
| Waiting with `until ! pgrep -f "just lint"` | That matches every session's runs, so it can wait forever. Run your own job in the background and wait for its exit notification. |
| A hand-written review watcher with no deadline (okf_mcp PR #1008, 2026-11-24) | The bot ignored a re-request and the loop waited about 3 hours, because nothing else wakes a coordinator. Use the repo's watcher, then `wait-brooke.sh`, and only then your own loop, with a deadline (step 4). |
| Running a script from an old copy in `$S`, or by a path saved in the state file (okf_mcp epic #958: an old plugin version's path kept running old scripts, then failed once pruned) | The copy outlives the skill version the session follows. Recopy the scripts at the start of every run and on resume, and take `$S` afresh (step 7 of **Before the first agent**). |
| Writing your own loop for what a repo script does (`gate.sh`, `watch-review.sh`, `merge-reviewed.sh`) | The scripts carry the timeouts, locks and re-triggers the loop lacks. If the repo has them, use them; write a loop only when it has none. |
| A CI watcher that waits for a fixed number of check runs | Older branches lack jobs added to `main` since, so it waits forever. Wait until runs appear, allow a grace period, then require none pending. |
| A review watcher that counts only stale notices posted after it started | It misses a notice already posted. Match a notice that names the PR's current head SHA, whenever it was posted. |
| A CI watcher that ignores merge conflicts | Each merge to `main` can conflict with the open PRs. Check `mergeable` first, and report `CONFLICTING` instead of waiting on CI. Check it again once CI finishes, waiting out `UNKNOWN` (GitHub recomputes it after `main` moves). After every merge, re-check the other open PRs. |
| Starting the implementer with no `model`, or as `Explore` or `Plan` | No `model` inherits the parent's model (the expensive one) and `Explore`/`Plan` are not implementers. Always `spawn` with no `subagent_type` and `model:` the implementer tier, and open the task with the `zidane-github-issue-to-pr` instruction. |
| A new agent addressing the review | Resume the original implementer (`resume: "<child label>"`), which has the context. The one exception is an escalation, whose new implementer takes over for every later round. |
| Starting an implementer on the escalation tier because the sub-issue touches locks, migrations or security | Always start on the implementer tier. The escalation tier only takes over on a recorded trigger (security block, two rounds, two CI failures). |
| Merging on the agent's word | Check CI, the review, the replies and the head the gates ran on yourself. |
| Running the full suite or release build on every pushed head | Fast gates per push. Heavy gates once, on the head the review clears (step 7). |
| Merging a head the heavy gates did not run on (a catch-up merge or a `chore: fmt` after they passed) | Every gate must pass on the exact head being merged. Run the heavy gates again on the new head. |
| Merging without explicit authorization | Stop at "ready to merge" and report. |
| Starting a blocked issue, or two issues that edit the same files | Respect the blocked-by edges. Serialize file overlaps. |
| A sub-issue PR opened against `main` | Check `baseRefName` before merging. Retarget with `gh pr edit P --base <M>`, then have the implementer merge `origin/<M>`. |
| Waiting for a sub-issue to auto-close | `Closes #N` doesn't fire on a non-default base. Close it yourself after the merge. |
| Letting `main` drift from `<M>` for the whole milestone | Sync each hotfix into `<M>` through a sync PR, so the final merge holds no surprises. |
| `git worktree remove` without `cargo clean` first | The worktree's build directory under `~/.cache/cargo-build/` is left behind, 30-47 GiB per agent worktree. Clean first (step 10). To clean up after the fact, re-create the worktree at the same path, run `cargo clean` there, and remove it again. The build directory's hash depends only on the path. |
| Writing "closes #N" or "doesn't close #N" in the milestone PR body | Any closing keyword before an issue number closes it on merge, negated or not, so the epic closes before the final audit. Leave the keywords out: "The epic stays open until the post-merge audit." |
| Squash-merging the final PR | Use a merge commit: it keeps each PR's history and the claims ledger's commit anchors. |

## Finishing

After the last sub-issue merges into `<M>`:
1. Remove any worktrees that are left, sync and audit worktrees included,
   running `cargo clean` in each first (step 10). Sync `main` into `<M>` one last time
   (as above) if it has moved.
2. **REQUIRED: invoke `github-epic-close-out <epic> --branch <M>`.** In
   pre-merge mode it audits every sub-issue, PR, plan task and design
   checkpoint against `origin/<M>`, and reports whether the milestone is ready
   for `main`. Don't open the final PR unless it validates.
3. **Open the milestone PR** from `<M>` into `main`. Its body lists the
   sub-issues and their PRs and links the close-out audit comment. Wait for CI
   green on its head and `mergeStateStatus` `CLEAN`. Request a review only if
   the project's reviewer is wanted on milestone PRs, or the sync merges
   needed conflict resolution; the pieces were reviewed already.
   **Keep closing keywords out of the body.** `close`, `closes`, `closed`, `fix`, `fixes`,
   `fixed`, `resolve`, `resolves` and `resolved` followed by an issue number close that issue when the PR
   merges into `main`, and negation doesn't stop it: "doesn't close #3" still closes
   #3 (PR #25 closed epic #3 before the final audit ran). Write "The epic stays open
   until the post-merge audit" and refer to issues as "epic #3" or "sub-issue #12".
4. **The final merge.** **Hard rule: nothing merges unless every gate, fast
   and heavy, passed on the exact head being merged.** Check that, then ask
   the user for the go-ahead (unless the standing authorization explicitly
   covers it), then run `gh pr merge <P> --merge`. Never squash or rebase
   this one.
5. **Re-run `github-epic-close-out <epic>`** against `main`: it confirms the
   merge commit is on `main` and CI on `main` is green, then closes the epic.
   Don't close the epic yourself. Then delete `<M>`
   (`git push origin --delete <M>`) once the epic is closed.
6. Record what you learned in the catalog: flakes, root causes, decisions, the
   reviewer's quirks. Put anything left unfixed in `/projects/things-to-fix.md`.
