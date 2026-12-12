---
name: zidane-github-issue-to-pr
description: "End-to-end workflow, for the zidane agent, that turns a GitHub issue into a pull request using the `gh` CLI. Reads the target issue, creates a feature branch, implements a fix, runs the fast gates (`just fmt`, `cargo clippy`, and tests narrowed to the change) to validate, has a fresh subagent on a different model audit the change's claims with claims-mcp (updating the repo's `claims.json` ledger when it has one), commits and pushes, opens a PR, and links the PR back to the issue as a comment. Use this skill whenever the user asks the agent to \"fix issue N\", \"work on issue N\", \"look at issue N and open a PR\", \"take a look at <github-issue-url>\", \"implement the fix for that issue\", or any similar phrasing that implies turning a GitHub issue into a ready-for-review PR. This is a push-through workflow — do not stop for confirmation between steps unless validation fails or the issue is genuinely ambiguous. For zidane; in Claude Code use `github-workflows:github-issue-to-pr` instead."
---

# GitHub Issue → PR

Push-through workflow: read an issue on GitHub, implement a fix, validate it, push a branch, open a PR, and comment back on the issue. No mid-flight check-ins unless a validation step fails or the problem is genuinely unclear.

## Who does the work

**If you are a subagent** (a `spawn`ed implementer), skip this section: you are the implementer, so run the steps below yourself, shell commands included. First read this skill's standing rules with `skills_read` (`references/implementer-rules.md`) and follow them throughout; a brief overrides one only when it says so explicitly.

**If you are the parent (top-level) session, delegate.** Don't run the steps below yourself.

- **Every piece of work goes to an implementer subagent:** one `spawn` per issue, with no `subagent_type` (never `Explore` or `Plan`) and `model` set to the **implementer tier**: a lower-cost mid-tier coding model (Sonnet class, such as `claude-sonnet-5-5`, or the equivalent tier from another provider such as OpenAI), picked with `model_search`. Always pass `model`: without it the child inherits your model, usually the expensive one. For several issues, put the `spawn` calls in one message; at most 3 run at once. Each returns when its PR is open. The claims auditor in Step 7a is not yours to spawn: the implementer dispatches it from inside its own run.
- **Give it a worktree.** If this session is already in a worktree for this issue, name that path and its branch in the brief. Otherwise run `git fetch` and `git worktree add .worktrees/<repo>-<N> -b <branch> origin/<base>` yourself (Step 4 has the branch naming). The worktree must be under the project or `/var/lib/zidane/machine/worktrees`, the only places zidane's shell can reach.
- **Brief it.** Open the `task` with: "You are the implementer for issue #N. Activate the `zidane-github-issue-to-pr` skill with `skills_use` and follow its subagent path, including the standing rules in its `references/implementer-rules.md`." Then give the repo (`owner/name`), the issue number or URL, the worktree path and branch, the PR's base, and anything specific to this task that the user said. The standing rules (gates, attribution, never merge) live in that reference file, so don't repeat them.
- **Avoid shell commands in the parent whenever you can.** Let the implementer read the issue, run `gh`, `git` and the gates. If you need to look at code, use `read_file` and `grep`, not `cat` or `grep` in `shell`. If you need to check the PR afterwards, one `gh pr view` is fine. Only reach for `shell` when no other tool can do the job and the work can't wait for the subagent.
- **Relay its report** to the user: the PR URL, gate results, claims-audit counts, and anything it flagged. Keep its child label (`child-N`, in the `spawn` result's header): once the PR has been reviewed, you `spawn` with `resume: "<child label>"` and the task "run `github-address-pr-review <P>` in your worktree". If it can't be resumed (for example in a later session), start a fresh implementer on the same worktree, branch and PR with that task.
- **Clean the worktree when the PR is done.** Once the PR has merged (or is abandoned) and nothing is still running there, delete the build output before the worktree goes.
  - If the repo ships a script for it, use it, after checking the file exists; okf_mcp's is `tools/agentic/remove-worktree.sh <path> --branch` (add `--base origin/<branch>` when the PR merged into a branch other than `main`).
  - Otherwise, in a Rust repo, run `cargo clean` in the worktree (bounded, for example `timeout 10m cargo clean`), then `git worktree remove`.
  - Why: `build-dir` in `~/.cargo/config.toml` puts each worktree's build in its own directory under `~/.cache/cargo-build/`, which `git worktree remove` leaves behind (30-47 GiB per worktree on okf_mcp). The implementer doesn't clean; its config leaves that to you.

## Prerequisites

Before starting, confirm:

1. **Inside a git repository.** `git rev-parse --show-toplevel` should succeed. If not, stop and tell the user.
2. **The `gh` CLI is installed and authenticated.** Run `gh auth status`. If `gh` is missing or unauthenticated, stop and tell the user — suggest they run `gh auth login` themselves in a terminal, since it is interactive.
3. **Working tree is clean-ish.** Run `git status --porcelain`. If there are uncommitted changes, ask the user whether to stash them before continuing — do not silently stash or commit their work onto a new branch.

## Step 1: Identify the target issue

Extract two things from the user's request: the **issue number** and the **repo** (`owner/name`). The user will usually only give the issue number and expect you to infer the repo from the current directory.

`gh` infers the repo from the git remote automatically, so inside the repo you can usually just use the issue number. To confirm what it resolved to:

```bash
gh repo view --json nameWithOwner,defaultBranchRef -q '.nameWithOwner, .defaultBranchRef.name'
```

If the user gave a full issue URL like `https://github.com/myorg/myrepo/issues/42`, parse owner/repo/number from the URL — the URL wins over the current remote. Pass it explicitly with `--repo myorg/myrepo` on every `gh` call.

If neither gives you a repo, stop and ask.

**Base branch.** The PR targets the repo's default branch unless the user or your brief names another base, such as a milestone integration branch (`milestone/<epic>-<slug>`). A named base replaces `<default-branch>` everywhere below: the branch's starting point, the ledger check in Step 7a and `--base` in Step 9. Check that it exists on the remote (`git ls-remote --exit-code origin <base>`) and stop if it doesn't. `Closes #N` doesn't auto-close the issue when a PR merges into a non-default branch; the coordinator closes it.

Note: for a GitHub Enterprise host, the URL host will not be `github.com`; `gh` handles this if the host is configured (`gh auth status` shows it). If it isn't, stop and tell the user.

## Step 2: Fetch the issue

```bash
gh issue view <number> --json number,title,body,labels,state,url,comments
```

Read:
- **title** — source of branch name and PR title
- **body** — the problem statement; read it carefully
- **labels** — useful for choosing a branch/commit prefix (`bug` → `fix-`, `enhancement` → `feat-`)
- **comments** — sometimes the actual desired fix is in a comment rather than the body. The `comments` field above includes them; `gh issue view <number> --comments` renders them more readably.
- **state** — if the issue is already `CLOSED`, stop and ask the user whether to proceed anyway.

## Step 3: Plan the fix briefly

Before editing, read the relevant source files to confirm the approach. State the plan in one short paragraph — for the record, not for permission — then proceed.

If after reading the code the intent is genuinely ambiguous (e.g., "X is broken" but three things could plausibly be X), stop and ask. Do not guess on fundamentals.

## Step 4: Create and check out a branch

Naming convention: `<prefix>-issue-<number>-<slug>` where:
- **prefix**: `fix` if labels contain "bug", `feat` if labels contain "enhancement" or "feature", otherwise `issue`.
- **slug**: 2–5 words, lowercase kebab-case, derived from the issue title, max ~40 chars.

Example: issue #42 titled "Panic when parsing empty config file" with label `bug` → `fix-issue-42-panic-empty-config`.

```bash
git checkout -b <branch-name>
```

If the branch already exists locally, append `-v2` (or higher) rather than clobbering it.

## Step 5: Implement the fix

Make the code changes. Keep edits scoped to what the issue asks for — this is not the time for drive-by refactors unless they are strictly needed for the fix.

## Step 6: Validate with the fast gates (mandatory)

Gates come in two kinds. Run only the **fast gates** before the first push:

- **Fast gates:** formatting, lint and static checks (clippy, policy lints), and the tests narrowed to the code you changed.
- **Heavy gates:** the full test suite, end-to-end or scenario tests, and the release build. They run once, on the head the reviewer has nothing left to flag. They do not run before this push. `github-address-pr-review` covers them.

A reviewer answers within about a minute, so most heavy-gate runs on an early head are spent on a head the review sends back.

Run these from the repo root, in order. **All of them must pass before you push.** If one fails, fix it and re-run the whole sequence from the top, since formatting or clippy fixes can affect tests.

```bash
just fmt
cargo clippy --all-targets -- -D warnings
cargo test <module-or-test-name>   # only the code you changed
```

Notes:
- For the narrowed tests, use the project's own recipe when it has one (for example `just test-cached <filter>`), else `cargo test <filter>`. Cover every module and test file the diff touches.
- Find the project's full gate list in its justfile, AGENTS.md or CI. Whatever it marks as slow is a heavy gate.
- `-D warnings` on clippy treats warnings as errors. If that turns out to be too strict for this project, drop `-- -D warnings` and just run `cargo clippy --all-targets`, but surface any warnings you see in the PR summary.
- If the project has no `Cargo.toml`, skip `cargo clippy` and note it in the summary. `just fmt` and the narrowed tests still run.
- If the project has no `justfile`, or the `fmt` / `test` recipes don't exist in it, **stop and tell the user**. This skill assumes that toolchain is present, and substituting silently is worse than asking.
- **A repository's own rules win where they are stricter.** If its AGENTS.md or your brief requires every gate before every push, follow that and run the heavy gates now.

If validation keeps failing after a few honest attempts, **do not push broken code.** Commit what you have on the branch locally, then stop and summarize for the user what's stuck. They can decide whether to push a draft/WIP PR manually or hand the work back.

### Also: exercise the artifact you just added

The commands above are the *workspace* gates. They check that Rust code still compiles, lints, and passes the tests you narrowed to. They do **not** validate the specific thing this PR delivers.

If your change adds or modifies a runnable artifact, run it. **Probe for the tools first** (e.g. `which docker`, `docker version`, `which helm`) before assuming they're absent — "deferred to a manual test plan" is the wrong default when the tool is one shell command away.

Examples:
- Added a `justfile` recipe → run the recipe.
- Added a `Dockerfile` → `docker build` it, check the resulting image actually runs, and verify any size/contract the issue specified.
- Added a Helm chart change → `helm template` it; if a kind/k3d is available, `helm install` into it.
- Added a CI workflow → if `act` is present, run it; otherwise at minimum lint it and inspect the job graph. `gh workflow view <name>` is also useful once the branch is pushed.

If the issue body specifies an acceptance criterion you can check locally (image size under N MiB, binary exits 0, output matches a snapshot), **actually check it** — don't restate it back as a future TODO.

If you genuinely can't run the artifact (no Docker daemon, no cluster, etc.), say so explicitly in the PR body and name the missing tool. Don't silently punt to the PR's manual test plan.

## Step 6a: Reconcile the plan and downstream issues

Only applies when the issue names a plan — "Implements Task N of
`docs/.../some-plan.md`" or similar. Skip if there is no such document.

That plan is a **live instruction set** for the tasks that have not been done
yet, not a historical record. Git holds the history. A plan describing code that
no longer exists is not a record, it is a set of wrong instructions with a date
on it.

So whenever your implementation differs from what the plan specifies — a
different API, a renamed symbol or method, a step that turned out unnecessary,
something you deliberately did not build — do all three of these **before you
commit**:

**1. Edit the plan.**

- Mechanical changes (a wrong method name, a changed signature, a superseded
  SQL statement): fix the code inline so the next person can copy it and have it
  compile.
- Design changes (a different structure, an approach replaced wholesale): leave
  the plan's code and add a short block quote above or below it —
  `> **Superseded (issue #N).** ...` — saying what shipped instead and naming
  the file to read. Do not transcribe a whole implementation into a plan.
- Something deliberately not built: say so, and say why, at the point where the
  plan asks for it.

The changelog records *why*. The plan must record *what*, because the plan is
what the next implementer executes from.

**2. Grep the plan for every symbol you changed.**

```bash
grep -n "<symbol>" <plan-path>
```

Do this for each renamed method, changed signature, dropped table, or removed
step — then check every hit that belongs to a task not yet implemented.

**This is the step that pays.** A method name that was wrong in your task is
usually still wrong in two or three later ones, and those are compile errors
somebody else eats, weeks from now, with no idea they were predictable. Fix them
in the same pass.

**3. Comment on the open issue for any later task your change affects.**

Name the task, say what changed, and say what they should do differently. An
issue that restates the stale detail in its own body needs editing, not just a
comment.

Then note the reconciliation in the PR body, so the reviewer sees the plan diff
was intentional rather than scope creep.

**Do not skip this because you wrote a changelog.** A changelog is append-only:
it is the right place for the reasoning and the wrong place for the instruction,
because nobody reads it at the moment it matters. Writing one is not evidence
the divergence has been handled.

## Step 7: Commit

Clear, descriptive commit message, roughly:

```
<type>: <short imperative summary, under ~72 chars>

<Optional body: what changed and why, wrapped around 72 chars.
If there are multiple logical changes, one paragraph each.>

Closes #<issue-number>
```

`<type>` maps to the same buckets as the branch prefix (`fix`, `feat`, `refactor`, `docs`, `chore`, etc.). The `Closes #N` trailer is important — GitHub auto-closes the linked issue when the PR merges into the default branch.

Split into multiple commits only if the fix is genuinely multi-step (e.g., a prep refactor then the actual fix). Otherwise one commit is cleaner. The claims ledger, if any, gets its own commit in Step 7a.

## Step 7a: Audit the claims (mandatory)

The gates in Step 6 check that the code builds and its tests pass. This step checks that the change does what the issue asked and what the PR body is about to say, and that it didn't break anything the project's claims ledger records as working. The full method is the "Auditing a pull request" section of the `claims-audit` skill (install it from claims-mcp, following [its install guide](https://hypotheosis.github.io/claims-mcp/guides/install.html#3-install-the-skill)); this step is the part this workflow must do.

**1. Pick the mode.**
- **Ledger mode**: `git ls-files --error-unmatch claims.json` succeeds. Findings go into the ledger and are committed on the branch.
- **Table-only mode**: no tracked `claims.json`. The audit runs the same way but makes **no** claims-mcp calls at all (a write creates `claims.json`, and even a read creates `.claims.json.lock`; delete either if it appears), and its results go into the PR body **without claim ids**. Ids recorded nowhere would not match those a ledger assigns later.
- **Which ledger the tools write.** The `claims` MCP server opens `claims.json` relative to the directory this session started in. If this checkout is not that directory (you are in a git worktree, for example), the MCP tools would write the wrong ledger and pin the wrong commit. In that case the auditor passes `"catalog": "<this checkout>/claims.json"` (absolute path) on **every** claims tool call, reads included. First, check that the server honours `catalog`: `list_claims` with `"catalog": "/nonexistent-claims-probe/claims.json"` must return an error **that names `/nonexistent-claims-probe/`** (a 0.2.5+ server cannot open a ledger in a missing directory; don't probe with an empty string, which some clients drop). If it succeeds, the server predates `catalog` (before 0.2.5) and is ignoring it; if it fails with any other error, the result is inconclusive (an old server reading its own ledger can fail for unrelated reasons). Either way, stop and ask the user to upgrade claims-mcp and restart the session or reconnect the server. Don't trust the tool schema you see for this; a client can keep showing the schema from before a reconnect.

**2. Draft the PR body now**, using the Step 9 template, into a scratch file. Its statements of fact are claims the audit checks.

**3. Dispatch the auditor: a fresh subagent on a different model** from yours (`spawn` with `subagent_type: "general-purpose"` and `model` set to a lower tier than yours, or another provider's model if you already run on the lower tier; `model_search` lists the ids). If you are a `spawn`ed implementer, the auditor rule in `references/implementer-rules.md` overrides this: the auditor runs on the implementer tier whatever model you run on. Give it only:
- the issue URL, title, body and any comments that change the requirements;
- the path of the draft PR body;
- the repo path and the commit range `<default-branch>..HEAD`;
- the mode and, in ledger mode, the ledger path and whether to pass it as `catalog` on every call;
- the instruction: "Follow the claims-audit skill's 'Auditing a pull request' section. Tag every claim about this PR itself rather than the product (the body's own wording, gate results and test counts, revert or mutation checks, measurements, reproductions) `pr-narrative`. Return, per claim: id (ledger mode only), statement, verdict, key evidence locator, ours or elsewhere, whether it is `pr-narrative`, and the `Fix:` step for anything not supported; then the `recheck` findings and the evidence ids you recorded."

Do **not** give it your plan, reasoning or summary of what you did. That is the producer's account, and the audit must not rest on it.

**4. Act on the verdicts.**
- **Refuted and ours.** These are claims from the issue or the PR body, or existing claims whose anchors this diff changed. Fix them. Fix the code, then go back through Step 6 (fast gates) and commit. If what was wrong is a statement in the PR body, correct the draft instead. Then send the same auditor (`spawn` with `resume: "<its child label>"`) the new commit range and the list of claims to re-audit; if it can't be resumed, start a fresh auditor on the same model with the previous hand-back. Repeat until no "ours" claim is refuted. If you can't get there after a few honest attempts, treat it like a validation failure: don't push, and report to the user.
- **Refuted and elsewhere.** These are problems in code this PR didn't touch. They stay recorded as refuted with their `Fix:` step and don't block the PR. List them in the PR body as pre-existing.
- **`not_enough_info`.** These never block. List each with what would decide it.
- **`pr-narrative` claims must not stay open.** Once the PR merges, nothing can make them true, and `github-claims-to-issues` only lists them for retirement. Before the PR opens, each must be `supported`. Otherwise, attach the evidence that decides it (a log, the record of the run) and re-audit, or remove the statement from the draft body and have the auditor retire the claim (ledger mode), with the reason "statement removed from the PR body".

Check the auditor's numbers against `audit_report` (ledger mode) before you copy them into the PR body. An agent's summary is not evidence.

**5. Commit the ledger (ledger mode).** Before committing, check whether main's ledger moved:

```bash
git fetch origin && git diff --quiet $(git merge-base HEAD origin/<default-branch>) origin/<default-branch> -- claims.json
```

If it changed, two branches have handed out the same ids. Git may merge that silently into a ledger the server refuses to read. Do not merge or edit `claims.json` by hand. Run `git checkout origin/<default-branch> -- claims.json`, have the auditor record its findings again from its hand-back, and update the ids in the draft PR body. Then:

```bash
claims-mcp --catalog claims.json verify
git add claims.json && git commit -m "chore(claims): audit the change for #<issue-number>"
```

`verify` must pass. If it doesn't, stop and tell the user; never run `claims-mcp seal --adopt`.

**6. Merge method.** Ledger anchors pin this branch's commits, and a squash or rebase merge leaves them `commit_missing`. Run `gh repo view --json mergeCommitAllowed -q .mergeCommitAllowed`. If it is `false`, say in the PR body and in your report that the ledger's anchors on this PR won't survive the merge.

## Step 8: Push

```bash
git push -u origin <branch-name>
```

`-u` sets upstream so future pushes from this branch are parameter-less.

## Step 9: Open the PR

```bash
gh pr create --base <default-branch> --head <branch-name> \
  --title "<title>" --body-file <path-to-body.md>
```

Write the body to a scratch file (uniquely named, such as `pr-<issue>-body.md`, outside the commit) rather than wrestling with shell quoting on a multi-line `--body`.

For `--base`, use the base branch the brief or user named (see Step 1), else the repo's default branch from step 1 (`defaultBranchRef.name`). If you skipped that, `git symbolic-ref refs/remotes/origin/HEAD` works too, falling back to `main` then `master`.

**Title**: Mirror the issue title, prefixed to match the branch type. E.g., issue titled "Panic when parsing empty config file" with a `bug` label → PR title `fix: panic when parsing empty config file`.

**Body template**:

```markdown
## Summary
<1–3 sentences on what this PR does and why>

## Changes
- <bullet per meaningful change>

## Validation
Fast gates, on head `<short-sha>`:
- `just fmt` ✅
- `cargo clippy` ✅
- `cargo test <filter>` ✅ (narrowed to the changed code)

Heavy gates (full test suite, end-to-end or scenario tests, release build): pending. They run once, on the head the review clears, and this section is updated then with the gates that ran and the head they ran on.

## Claims
<From Step 7a. A table of every claim the audit checked: the issue's
requirements, this body's own statements, and existing ledger claims
it re-audited. Refuted first, then not_enough_info, then supported.

| Claim | Verdict | Evidence |
|-------|---------|----------|
| CLM-0044 "README lists every subcommand" (pre-existing) | refuted | `seal` missing from README.md:120; Fix: add it |
| CLM-0190 "parse_config rejects files over 1 MiB" | supported | `cargo test config::too_large` (1 passed) |

Ledger mode: start each Claim cell with its id, and end the section with
"Merge with a merge commit: the ledger's anchors pin this branch's commits."
Table-only mode: no ids anywhere, and one line: "This repository has no
claims ledger; these findings were not recorded."
With more than about eight supported claims, collapse them into one line
listing each with a short citation.>

## Manual Test Plan
<Steps the reviewer can run to independently verify this change.
This is for the reviewer, not a TODO list for the author — anything
the author skipped belongs in the Validation section above, marked
honestly as not-yet-run. Write concrete commands with expected
outcomes, e.g.:

- `just controller-image-build` → succeeds; tagged `:dev` image present.
- `docker images myorg/mycontroller:dev` → size < 25 MiB.
- `docker run --rm myorg/mycontroller:dev --help` →
  binary loads under distroless (exits non-zero outside k8s is fine).

If the change has no reviewer-verifiable behavior beyond reading the
diff, delete this section rather than padding it.>

Closes #<issue-number>
```

Fill in real content for Summary and Changes. The Validation section should reflect what actually passed, and on which head. Do not tick boxes you did not run.

`gh pr create` prints the PR URL on success — capture it, you need it for the next step.

## Step 10: Link the PR back to the issue

```bash
gh issue comment <issue-number> --body "Opened PR #<pr-number> to address this: <pr-url>"
```

The PR URL comes from `gh pr create`'s output. If you lost it, `gh pr view --json number,url` on the current branch will get it back.

`Closes #N` in the PR body already creates a logical link — and GitHub cross-references the PR into the issue timeline automatically — so this comment is partly redundant. Keep it anyway: it puts the URL in the timeline explicitly rather than as a subtle reference event.

## Step 11: Report back to the user

End with a short summary:
- branch name
- PR number and URL
- which fast gates passed, and that the heavy gates are pending until the review clears
- the claims audit: mode, counts by verdict, any refuted "elsewhere" claims, and whether the ledger was committed
- anything surprising encountered along the way

Keep it tight. The links are the point.

## Edge cases worth remembering

- **Dirty working tree at the start**: ask before stashing; never silently move the user's work.
- **Detached HEAD or otherwise unusual branch state**: stop, show `git status`, ask.
- **Issue references other issues/PRs as dependencies**: read them. If the fix is blocked by something unmerged, say so in the summary and don't push half a fix.
- **Validation flakes (known flaky test)**: re-run once. If still red, treat it as a real failure.
- **The claims MCP server is not connected, or predates `catalog`** (ledger mode only; table-only mode needs no server): stop before Step 8 and ask the user to connect or upgrade it (restart the session, or reconnect the server). If the user says to go on without it, skip the ledger, say so in the PR body's Claims section and in your report, and don't claim an audit that didn't run.
- **Pushing more commits after the audit** (review fixes, a merge of main): anchors stay pinned to the commits they were recorded on. Re-run Step 7a for the claims the new commits affect (`recheck` lists them), and re-check that main's ledger hasn't moved before pushing.
- **Remote is a fork**: `gh pr create` detects the fork/upstream relationship and prompts for which repo to open the PR against. Since the prompt is interactive and will hang, be explicit: `--repo <upstream-owner>/<repo>` and `--head <your-user>:<branch>`. Confirm the topology with `git remote -v` and `gh repo view --json parent` first.
- **`gh` asks to create a fork**: it does this when you lack push access to origin. Stop and ask the user — forking on their behalf is not yours to decide.
- **Non-Rust project**: skip `cargo clippy`, keep the `just` commands (fast gates). If `just` isn't set up either, stop and ask.
- **Issue is in a different repo than the code**: pass `--repo` on `gh issue view` / `gh issue comment` for the issue's repo, but open the PR against the code's repo. Say so in the summary.
