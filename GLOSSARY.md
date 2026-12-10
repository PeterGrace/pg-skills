# Glossary

These skills are written for my own setup, so they name my bots, servers, projects and
habits. This page says what each of those is, so you can map it onto your own setup
before you install a plugin. Each entry ends with **Adapt:**, saying what to change.

## People and bots

### Brooke (`brooke-reviews[bot]`)

My pull-request review bot: the GitHub App of *prrb*, my self-hosted LLM PR
reviewer, named after my cat. She reviews every PR, posts a scored verdict, inline
comments and a security section, and acknowledges a request with an 👀 reaction.
Posting `/prrb` on a PR asks her to review it again. The `github-issue-burndown`
scripts read her reviews (`brooke-ok.sh`, `wait-brooke.sh`, `brooke-security.sh`,
`merge-if-ready.sh`).
On Forgejo she posts as the user whose token prrb holds, so `forgejo-epic-to-merged-prs`
recognises her reviews by their `**Quality score:**` opening. There she reviews when a PR
opens and again only on `/prrb` at a changed head; a push alone doesn't start a review.
**Adapt:** put your reviewer's login in the `bot=` line of each of those scripts and your bot's
re-trigger command in place of `/prrb`. If no bot reviews your PRs, review them
yourself where the skills wait for Brooke. Which skills need a reviewer is on the
[dependencies page](https://petergrace.github.io/pg-skills/reference/dependencies/#review-bot).

### pgrace

Me. Dated notes such as "(pgrace, 2026-11-15)" record a decision I made and when.

## Agents and models

### `issue-implementer`

A Claude Code subagent, shipped in the `github-workflows` plugin, that implements
one issue end to end in a git worktree (via `github-issue-to-pr`), then answers
the review. The GitHub coordinator skills (`github-epic-to-merged-prs`,
`github-issue-burndown`, `github-issue-to-pr` when it fans out) always start their implementers as this agent.
**Adapt:** read its standing rules (gates, shared-machine etiquette, what it may
never do) and change those that don't match how you work.

### `forgejo-issue-implementer`

The Forgejo counterpart, shipped in the `forgejo-workflows` plugin, so that plugin
works without `github-workflows`. It runs `forgejo-issue-to-pr` and answers each
review on its own, without asking. `forgejo-epic-to-merged-prs` and
`forgejo-issue-to-pr` start their implementers as this agent. Its standing rules
are a copy of `issue-implementer`'s, and a test fails if the two drift apart.
**Adapt:** change the rules in both agents together.

### Sonnet-first, Opus to escalate

My model policy for subagents. Implementers and auditors run on Sonnet. A PR moves
to Opus only when a skill's escalation triggers fire, such as a security finding or
repeated failed review rounds. I set this to keep within my usage limits.
**Adapt:** change the `model` the skills pass if your limits or budget differ.

The `zidane-workflows` skills state the same policy by tier rather than by model, so it
works with any provider: the **implementer tier** is a lower-cost mid-tier coding model
(Sonnet class) and the **escalation tier** is that provider's top model (Opus class). The
coordinator picks both ids with `model_search` and records them in its state file.
**Adapt:** change the tier definitions if your provider's line-up differs.

### zidane

My terminal coding-agent harness. The `zidane-workflows` plugin ports the
subagent-driving `github-workflows` skills to it: implementers are started with
`spawn` and later continued with `spawn` `resume`, their standing rules live in
`zidane-github-issue-to-pr/references/implementer-rules.md` instead of an agent file,
and coordinators copy their scripts out with `skills_read`, because zidane's shell
can't read the installed skill directory.
**Adapt:** if you use Claude Code, install `github-workflows` and skip this plugin.

## Servers and tools

### The knowledge catalog (Telekin, OKF)

My private catalog of notes about my systems, projects and processes, in Open
Knowledge Format and served over MCP by Telekin. Skills point to concepts in it,
such as `/processes/subagent-pr-workflow.md`, as background reading. You can't read
it. Telekin, and the open-source server you can self-host, are on the
[dependencies page](https://petergrace.github.io/pg-skills/reference/dependencies/#telekin),
with the skills that use it. **Adapt:** skip those pointers, or point them at your own docs.

### claims-mcp and `claims-audit`

My MCP server and skill for auditing a change's claims: a ledger (`claims.json`)
of claims, evidence and supported/refuted verdicts. The `*-issue-to-pr` skills run
`claims-audit` on a fresh subagent before opening a PR. Where to get them, and which
skills need them, is on the dependencies page for
[claims-mcp](https://petergrace.github.io/pg-skills/reference/dependencies/#claims-mcp) and [claims-audit](https://petergrace.github.io/pg-skills/reference/dependencies/#claims-audit). Only `claims-audit` is required;
claims-mcp is needed only for ledger mode. **Adapt:** install
`claims-audit` (and claims-mcp if you want a ledger), or drop that step and review the PR against the issue yourself.

### superpowers

The [superpowers](https://github.com/obra/superpowers) Claude Code plugin. Skills
that name `superpowers:<skill>` (for example `superpowers:writing-plans`) need it
installed. See its [dependencies entry](https://petergrace.github.io/pg-skills/reference/dependencies/#superpowers).

### forgejo-mcp

[raohwork/forgejo-mcp](https://github.com/raohwork/forgejo-mcp), the MCP server
the `forgejo-*` skills use to talk to a Forgejo instance
([dependencies entry](https://petergrace.github.io/pg-skills/reference/dependencies/#forgejo-mcp)). **Adapt:** configure it for
your Forgejo host and token.

## Conventions

### Gates: `just fmt`, `cargo clippy`, `just test`

Most of my repos are Rust with a `justfile`, and these are the checks that must be
green before a push (some repos add `just lint` or `just test-cached`).
**Adapt:** swap in your project's format, lint and test commands.

### Cargo `build-dir` and `cargo clean` before removing a worktree

My `~/.cargo/config.toml` sets `build-dir` so each checkout builds under
`~/.cache/cargo-build/`. `git worktree remove` doesn't delete that directory, and an
agent worktree's build can reach 30-60 GiB, so the skills run `cargo clean` in a
worktree before removing it. **Adapt:** harmless if you build into `target/`; keep
it if you also use `build-dir`.

### okf_mcp and autobots

Two of my repositories that the skills use as examples: okf_mcp (the catalog
server, with its `tools/agentic/remove-worktree.sh` script) and autobots (which has a
shared gates lock and a long kind smoke test that agents must not run locally).
**Adapt:** ignore them, or add the equivalent quirks of your repos.

### The `accepted` label

Marks an issue I've triaged and want implemented. `github-issue-burndown` works
through the open `accepted` issues, highest priority first. **Adapt:** pass your own
label.

### The `burndown-blocked` label

Marks an `accepted` issue that needs a person's decision before it can be worked.
`github-issue-burndown` adds it when it gets stuck and skips issues that carry it;
`github-claims-to-issues` adds it when it can't tell whether the product or the
claim should change. Remove it once the question is answered. **Adapt:** pass
your own label to `next-issue.sh`, and rename it in `claims_to_issues.py`.

### Milestone integration branches (`milestone/<epic>-<slug>`)

`github-epic-to-merged-prs` merges each sub-issue's PR into one integration branch
for the epic, then merges that branch into `main` once at the end.
