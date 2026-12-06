---
name: forgejo-epic-to-merged-prs
description: "Use when a Forgejo epic, milestone or plan is broken into several sub-issues and the user wants them carried through to merged PRs by background subagents, one issue each in its own worktree, with each PR reviewed by a person or review bot, the review answered, and the PR merged into a milestone integration branch that lands on main in one final merge. Works through the forgejo-mcp server. Triggers on \"run the sub-issues with subagents\", \"execute epic N\", \"work through milestone N's issues\", \"fan out the issues\", \"take each sub-issue to a PR\" on a Forgejo repository, or \"keep going the way we did before\" after this flow has been used."
---

# Forgejo Epic → Merged PRs (subagent coordinator)

You coordinate and the subagents implement. Each sub-issue gets its own
background agent, its own git worktree and its own PR. The PRs merge into a
**milestone integration branch**, not `main`. `main` gets the whole milestone
in one final merge once it is complete, so it stays free for production
hotfixes in the meantime.

Your job:
- choose what runs next and write each agent's brief;
- watch for reviews and CI;
- tell the agent to answer its review;
- merge and clean up.

Don't write the feature code yourself.

This is the Forgejo port of `github-workflows:github-epic-to-merged-prs`. The
flow is the same. What changes is how you reach the forge: through the `forgejo`
MCP tools (`get_pull_request`, `list_pull_request_reviews`,
`list_pull_request_review_comments`, `list_issue_dependencies`,
`create_issue_comment`, `edit_issue`) and plain git, not `gh`.

The canonical write-up is the catalog concept `/processes/subagent-pr-workflow.md`
in catalog `peter-grace` on the Telekin server. Read it, and the project's own
concept (for its reviewer, gates and quirks), before starting.

**REQUIRED:**
- **The agents run:** `forgejo-workflows:forgejo-issue-to-pr`, then the address
  procedure in
  [references/address-review.md](references/address-review.md).
- **Agent definition:** the agents are `github-workflows:issue-implementer`, so the
  `github-workflows` plugin must be installed.
- **Upstream of this skill:** a checked-in plan, then
  `forgejo-workflows:forgejo-issue-to-subissues` on the epic, which needs the
  user's acceptance.

Don't hand the review to `forgejo-workflows:forgejo-address-pr-review`. It stops
to ask the user about every comment, so a background agent would hang on it.

## What Forgejo lacks, and what to do instead

| GitHub flow uses | On Forgejo |
|---|---|
| Sub-issues API | The epic *depends on* each sub-issue. List them with `list_issue_dependencies` on the epic, and read the index comment `forgejo-issue-to-subissues` posted. |
| `wait-brooke.sh` and `gh` loops | There is no shell client. Wait with a background `sleep`, then read reviews through the MCP tools (step 4). |
| `gh pr merge` | forgejo-mcp has no merge tool. Merge with git and push the base (step 7). Forgejo marks the PR merged when its head lands in the base, if the repo's manual-merge detection is on. |
| `github-epic-close-out` | Not ported yet. Run the close-out checklist in **Finishing** yourself. |
| A review's `commit_id` | The MCP review listing doesn't show it. Treat any review with an id above the last one you saw as the new round. |

## Before the first agent

1. **The issues exist.** Run `get_issue` on the epic and `list_issue_dependencies`
   on it, then `list_issue_dependencies` on each sub-issue for its blockers. If the
   epic depends on nothing and has no index comment, run
   `forgejo-issue-to-subissues` first.
2. **The reviewer.** Find out who reviews, from the project's catalog concept or
   from `list_pull_request_reviews` on a recently merged PR.
   - **Recognise the review by its content, not only its author.** On Forgejo,
     Brooke posts as the user whose token prrb holds, often the repo owner. Her
     reviews start with `**Quality score:**`.
   - **Know the re-review trigger.** Brooke reviews a PR when it opens. After that
     she reviews again only when someone comments `/prrb` on a changed head; a push
     alone never starts a review.
   - **No reviewer:** ask the user whether to merge without a review.
3. **Merge authorization.** Merge only if the user has explicitly said you may
   merge in this project. Record the conditions they gave in the catalog and in
   memory.
   - **Not authorized:** run the flow up to "review addressed, CI green", then
     report each PR as ready for them to merge.
   - **Sub-issue PRs:** a standing authorization covers them, into the milestone
     branch.
   - **The final merge into `main`:** needs the user's go-ahead at that time,
     unless they've said explicitly that the standing authorization covers it.
4. **How you merge.** Call `get_repository`.
   - **Merge style:** note the allowed merge styles, and whether manual-merge
     detection is on (a field like `autodetect_manual_merge`).
   - **Detection off:** a git merge leaves the PR open. Ask the user to turn
     detection on, or to merge each PR in the web UI when you report it ready.
5. **The gates.** Find the project's lint and test commands in its justfile,
   Makefile or CLAUDE.md. Every agent must pass them before it pushes.
6. **The milestone branch.** Name it `milestone/<epic>-<slug>`. If the epic or the
   catalog already names one, reuse it. Otherwise cut it from `origin/main` after
   the plan PR has merged, and push it:
   ```bash
   git fetch origin && git push origin origin/main:refs/heads/milestone/<epic>-<slug>
   ```
   Put its name in a comment on the epic, and in every brief.
7. **CI and the reviewer cover PRs into it.**
   - **CI:** check that it runs on pull requests into a non-default base. In
     `.forgejo/workflows/*.yml` (or `.gitea/workflows/`, or
     `.github/workflows/`, which Forgejo Actions also reads), an
     `on.pull_request.branches` filter listing only `main` skips them.
   - **The reviewer:** check that it reviews PRs whose base isn't the default
     branch, from the project's concept or the first PR's reviews.
   - **If either doesn't,** stop and ask the user. Changing CI config is a repo
     change, and merging unreviewed or untested work isn't the deal.
   - **Protection on `main`:** note anything the final merge must satisfy.
   - **No CI at all:** say so. The gates the agents run are then the only test
     evidence, so run them yourself on `<M>` before the final merge.

## The loop

Repeat until every sub-issue is merged into the milestone branch. Below, `<M>`
is the milestone branch and `O/R` the repo.

1. **Pick the ready issues.** An issue is ready when all its blockers have
   merged into `<M>` and are closed.
   - Start ready issues in parallel only if they touch different files.
   - Serialize the ones that would conflict. The plan's Files lists tell you
     which.
2. **Create a worktree.** Run
   `git worktree add .worktrees/<repo>-<N> -b <type>-issue-<N>-<slug> origin/<M>`
   after a `git fetch`. Never reuse another agent's worktree.
3. **Start the agent in the background** with the brief below.
   - **Agent type:** `subagent_type: "github-workflows:issue-implementer"`. Never use
     `general-purpose`, `claude` or a fork for this.
   - **Agent id:** keep it, because the same agent must answer the review.
   - **Model:** always start on Sonnet. Leave `model` off the call; the
     definition defaults to Sonnet. Opus is only for taking over a PR, never a
     first attempt (see **Escalating to Opus**).
4. **Watch the review.** When the agent reports its PR, record the highest
   review id on it (`list_pull_request_reviews`, last page). Then:
   - **First round:** the PR's opening triggers it. Start a background
     `sleep 540` (`run_in_background`). Never use a foreground sleep.
   - **After every later push:** first post `/prrb` (`create_issue_comment`),
     then start the sleep. Brooke won't review the new head otherwise.
   - **When the sleep ends:** list the reviews again. A review with an id above
     the one you recorded, whose body has the reviewer's marker, is the new
     round. Read its inline comments with `list_pull_request_review_comments`.

   Don't wake more often than this. Each wake-up re-reads your whole context.
5. **If no review arrives** by the end of the sleep:
   1. **Read the PR's timeline comments** (`list_issue_comments`) since your
      `/prrb`. A bot often explains a skip there.
   2. **Stale branch:** tell the PR's agent to `git merge origin/<M>` (never
      rebase or force-push), re-run the gates and push. Then post `/prrb`.
   3. **No explanation:** post `/prrb` once more and sleep again.
   4. **Still nothing after the second try:** check the review service if you
      can reach it. For prrb, its worker logs show a failed review job, such as a
      provider overload. Then report the PR to the user, and carry on with the
      others.
6. **When the review lands,** check the escalation triggers first, while the PR
   is still on Sonnet (see **Escalating to Opus**). Unless one fires, message the
   same agent with SendMessage:
   > Answer review <review id> on PR <P> with the procedure in `references/address-review.md` (paste its steps), keep the gates green, push, and report each comment's disposition and the new head SHA.

   Paste the procedure's steps into the message: the agent can't read this
   skill's files by their loaded path.

   Count the address rounds per PR in the state file. When a round ends with
   every comment answered and nothing changed, there is no new head, so `/prrb`
   would be a no-op. Treat the review as addressed.
7. **Before merging, check the conditions yourself** with `get_pull_request`:
   - the PR's base is `<M>`, not `main`;
   - CI is green on its head, if the repo has CI (the PR's status, or
     `list_action_tasks`);
   - the latest review exists, and every inline comment on it has a reply;
   - it is mergeable.

   If all hold, merge it the way step 4 of **Before the first agent** settled:
   ```bash
   git fetch origin
   git worktree add .worktrees/<repo>-merge-<P> origin/<M>
   git -C .worktrees/<repo>-merge-<P> merge --no-ff origin/<branch> \
     -m "Merge pull request #<P> from <branch> into <M>"
   git -C .worktrees/<repo>-merge-<P> push origin HEAD:<M>
   git worktree remove .worktrees/<repo>-merge-<P>
   ```
   Use a merge commit, never a squash: claims-ledger anchors pin the branch's
   commits. Then check with `get_pull_request` that the PR shows as merged. If it
   still shows open after a minute, detection is off; tell the user.
8. **Close the sub-issue yourself.** `Closes #N` fires only on a merge into the
   default branch.
   - Close it with `edit_issue` (`state: closed`).
   - Post a comment: "Merged into `<M>` by #<P>; reaches main with the milestone
     merge."
   - The dependency edges count it as done from then on.
9. **Clean up.** First delete the worktree's build output, then remove the
   worktree, delete the local branch and fetch. Re-check which issues are now
   unblocked.
   - **Rust repo** (a `Cargo.toml` at the worktree root): run `cargo clean` in
     the worktree before `git worktree remove`:
     ```bash
     (cd .worktrees/<repo>-<N> && timeout 10m cargo clean)
     git worktree remove .worktrees/<repo>-<N>
     git branch -d <type>-issue-<N>-<slug>
     ```
     `~/.cargo/config.toml` can set a `build-dir` outside the checkout, one hashed
     directory per worktree. `git worktree remove` leaves that directory behind,
     at 30-47 GiB per agent worktree.
   - **Still running:** don't clean while the agent, or anything else, is still
     running in that worktree.

### Escalating to Opus

Opus takes over a PR from its Sonnet implementer only on one of these triggers:
- **Security:** the review marks a security problem blocking and sinks the score.
  For Brooke, that's a score under 80 with a `**Blocking:**` item in her
  `### Security` section.
- **Review rounds:** two Sonnet address rounds are done, and the review on the
  new head still has blocking or inline comments.
- **CI:** the agent has failed twice to get CI or the gates green on its own
  changes, not on a known flake.

An agent reporting the sub-issue as ambiguous, or as conflicting with the plan,
isn't a trigger. Take that to the user.

To escalate:
1. Tell the Sonnet agent to stop every loop it started and report. Check that
   nothing still runs in the worktree.
2. Start a new `github-workflows:issue-implementer` with `model: "opus"` on the
   **same** worktree, branch and PR. Its brief is the normal one, with **What to
   do** replaced by:
   - the PR and head SHA it takes over;
   - the trigger and its evidence;
   - the rounds so far and the reviewer's unresolved points;
   - "answer the review with the address procedure; build on the existing work,
     don't start over".

   It answers every later round.
3. Record `model: opus (<trigger>: <evidence>)` in the state file and in your
   report. A model change without a recorded trigger is a mistake.

If Opus has done two address rounds and the review is still blocking, stop on
that PR. Report it to the user with the reviewer's points, and carry on with the
other sub-issues.

When `<M>` moves under an open PR because another PR merged, tell that PR's
agent to merge `origin/<M>` before its review, or right after it.

**When `main` moves** (a hotfix landed), bring it into `<M>` soon. That keeps
the final merge small and tests the milestone against production code. Don't
push a merge straight to `<M>`; open a sync PR:
```bash
git worktree add .worktrees/<repo>-sync-<date> -b sync-main-into-<M>-<date> origin/<M>
git -C .worktrees/<repo>-sync-<date> merge origin/main   # never rebase
```
Push it and open a PR into `<M>` (`create_pull_request`).
- **Clean merge:** merge the PR once CI is green, without a review. Its code was
  already reviewed on `main`.
- **Conflicts resolved:** request a review as for any PR.

Then have the agents of open PRs merge `origin/<M>`.

## Keeping your context small

Every turn re-reads your whole context. Coordinator sessions have run at a
median of 430k context tokens and taken 400-900 turns per epic.

1. **State file.** Keep the run's state in
   `$(git rev-parse --git-common-dir)/coordinator/epic-<epic>.md`, outside the
   tree.
   - **What it holds:** the milestone branch, reviewer, gates, merge method and
     merge authorization, and one line per sub-issue. Each line gives the
     status, worktree, branch, PR, agent id, model, review round, last seen
     review id and next action.
   - **When to update it:** at every state change: agent started, PR opened,
     review landed, merged, cleaned up. A compacted or fresh session carries on
     from this file.
   - **Plugin paths:** don't write expanded paths
     (`~/.claude/plugins/cache/<market>/<plugin>/<version>/...`) into it, or into
     briefs and memory.
2. **Checkpoint, then suggest a compact.** Update the state file at each of
   these points:
   - when planning ends, before the first agent starts;
   - after every third merge into `<M>`;
   - before **Finishing**.

   End that message with a line ready to paste:
   `/compact Continue forgejo-epic-to-merged-prs <epic> from <state file>. Keep agent ids, open PRs, last review ids and their next actions.`

   You can't run `/compact` yourself, so don't wait for it; keep driving the
   loop.
3. **Resume.** If a state file exists for the epic, or you're invoked with
   `--resume`, read it. Check it against Forgejo (`list_pull_requests` and the
   sub-issues' states) and the running agents, then carry on. Skip the
   pre-flight checks the file already records.
4. **Fewer, cheaper turns.**
   - One background sleep per PR round. Don't check on a running agent or
     sleep: you're notified when it finishes.
   - When several PRs wait at once, one sleep can cover them all.
   - Read only what you need: the latest page of reviews, and only the new
     review's inline comments.
   - Batch catalog updates into one changeset per checkpoint, not one per PR.
5. **Compaction.** The `github-workflows` plugin's `PreCompact` hook prints the
   files under `coordinator/` into every compaction, so this skill's state file
   survives too. For long runs, set `autoCompactWindow` to about 300000.

## The agent brief

Each agent knows only its `issue-implementer` definition and its brief. The
definition covers the standing rules, so the brief holds what's specific to this
issue. Repeat a standing rule only to override it.

```
You are implementing Forgejo issue #<N> (<title>) in <owner>/<repo> on <forge host>.

## Where to work
Work ONLY in <abs worktree path>, branch <branch>, created from origin/<M> at <sha>.
Base branch: <M> (the milestone integration branch). Open the PR into <M>, never main,
and use origin/<M> wherever a skill says origin/main or the default branch.
That base includes: <merged sibling issues>. Use absolute paths; don't cd to the main checkout.

## What to do
Run the `forgejo-workflows:forgejo-issue-to-pr` skill with argument `<N>` and follow it end to end.
Use the forgejo MCP tools for the forge; there is no `gh` here.

## Project specifics
- The plan <path> is authoritative; this issue is Task <k>. If the code has to differ,
  correct the plan in the same PR with a dated "> **Corrected (issue #<N>).**" note.
- <changelog convention, known flakes and how to recognise them, decisions to honour>

## Parallel work
<other open PRs and the files they touch>

## Gates
<lint and test commands> must be green before you push.

## Shared machine
- Write logs only inside your worktree (e.g. target/i<N>-logs/).
- Never kill processes by pattern; kill only PIDs you started.
- Don't add CPU load.

## When done
Don't merge, and don't post `/prrb`. <commit and PR attribution lines>. Report the PR
number and URL, gate results with test counts from YOUR log, and plan divergences. Keep
your context: I'll message you with the review to answer once <reviewer> has reviewed.
```

## Common mistakes

| Mistake | Fix |
|---|---|
| Waiting for a re-review after a push without posting `/prrb` | On Forgejo, Brooke reviews again only on `/prrb` at a changed head. Post it after every push. |
| Matching the reviewer by login alone | On Forgejo, Brooke posts as the token's user, which may be the repo owner. Match the `**Quality score:**` marker and a review id above the last one seen. |
| Sending an agent to `forgejo-address-pr-review` | It asks the user about each comment, and a background agent hangs. Send the steps of `references/address-review.md`. |
| Posting `/prrb` after an "explain only" round | With no new commits the head is unchanged, so prrb skips it. Treat the round as addressed. |
| Treating "no review" as a lost webhook | Read the PR's timeline comments first. Then retry `/prrb` once, and check the review service's logs (a provider overload fails the job). |
| Squash-merging into `<M>` or `main` | Use `merge --no-ff`: it keeps each PR's history and the claims ledger's commit anchors. |
| Pushing a git merge with manual-merge detection off | The PR stays open and looks unmerged. Check `get_repository` first, and fall back to the user merging in the UI. |
| Waiting for a sub-issue to auto-close | `Closes #N` doesn't fire on a non-default base. Close it with `edit_issue` after the merge. |
| Starting the implementer as `general-purpose` (or with no `subagent_type`) | It inherits the parent's model and none of the standing rules. Always use `subagent_type: "github-workflows:issue-implementer"`. |
| A new agent addressing the review | Use the original agent, which has the context. The one exception is an escalation to Opus. |
| Starting an implementer on Opus because the issue looks hard | Always start on Sonnet. Opus takes over only on a recorded trigger. |
| Merging on the agent's word | Check CI, the review and the replies yourself. |
| Merging without explicit authorization | Stop at "ready to merge" and report. |
| Starting a blocked issue, or two issues that edit the same files | Respect the dependency edges. Serialize file overlaps. |
| A sub-issue PR opened against `main` | Check the base before merging. Have the agent retarget it, or close it and open one into `<M>`. |
| `git worktree remove` without `cargo clean` first | The build directory is left behind. Clean first (step 9). |
| Writing "closes #N" or "doesn't close #N" in the milestone PR body | Any closing keyword before an issue number closes it on merge, negated or not. Write "The epic stays open until the post-merge audit." |

## Finishing

After the last sub-issue merges into `<M>`:

1. **Tidy up.** Remove any worktrees that are left, sync and merge worktrees
   included, running `cargo clean` in each first (step 9). If `main` has moved,
   sync it into `<M>` one last time (as above).
2. **Close-out audit (pre-merge).** There's no Forgejo close-out skill yet, so
   check against `origin/<M>` yourself:
   - every sub-issue is closed, and its PR is merged into `<M>`;
   - every task in the plan maps to merged work;
   - the plan's verification task passes on `<M>`: run its gates in a fresh
     worktree of `origin/<M>`;
   - every PR had a review, and its comments were answered.

   Post the result as a comment on the epic. Don't open the final PR unless every
   item holds.
3. **Open the milestone PR** from `<M>` into `main` with `create_pull_request`.
   - **Body:** list the sub-issues and their PRs, and link the audit comment.
   - **Before merging:** wait for CI green on its head, if there is CI.
   - **Review:** request one only if the project's reviewer is wanted on
     milestone PRs, or the sync merges needed conflict resolution.
   - **Closing keywords:** keep them out of the body. `close`, `closes`,
     `closed`, `fix`, `fixes`, `fixed`, `resolve`, `resolves` and `resolved`
     followed by an issue number close that issue on merge, even when negated.
     Refer to issues as "epic #3" or "sub-issue #12".
4. **The final merge.** Ask the user for the go-ahead, unless the standing
   authorization explicitly covers it.
   - **Protected `main`:** have the user merge in the web UI with a merge commit.
   - **Unprotected `main`, and the user says to:** merge with git the same way
     as step 7, into `main`.

   Never squash or rebase this one.
5. **Close the epic.** Confirm the merge commit is on `origin/main` and CI on
   `main` is green, then close the epic with `edit_issue` and a comment linking
   the milestone PR. Close the Forgejo milestone, if there is one. Delete `<M>`
   (`git push origin --delete <M>`).
6. **Record what you learned** in the catalog: flakes, root causes, decisions,
   the reviewer's quirks. Put anything left unfixed in
   `/projects/things-to-fix.md`.
