#!/usr/bin/env python3
"""Turn a claims-mcp ledger's refuted and not_enough_info claims into GitHub issues.

Two steps, with the drafting in between done by the agent:

    claims_to_issues.py candidates --ledger claims.json --issues issues.json --out candidates.json
    claims-mcp recheck --catalog claims.json --json > recheck.json   # in a checkout at HEAD
    claims_to_issues.py drift --recheck recheck.json --candidates candidates.json [--keep kept.json]
    claims_to_issues.py file --repo OWNER/REPO --candidates candidates.json \
        --drafts drafts.json --issues issues.json --results results.json [--dry-run]

``issues.json`` is the repository's complete issue list, from
``gh issue list -R OWNER/REPO --state all --limit 100000 --json number,title,body,state,closedAt,url``.

A claim is a candidate when it is active (not retired), its latest verdict is ``refuted`` or
``not_enough_info``, and none of the following covers it:

* an open issue that names its id (``CLM-0438``) in its title or body;
* a closed issue that names it and was closed after the latest verdict (the fix landed and
  the claim is waiting to be re-audited);
* an active child claim (one whose ``derived_from`` names it) that is itself refuted or
  not_enough_info: the child's issue covers it.

A claim tagged ``pr-narrative`` is never filed: its subject is a pull request's own text or
what its author ran or saw (gate results, revert checks, measurements), which no product
change can make true. It is listed to retire instead. A drafter can give the same verdict to
an untagged claim with the ``retire`` resolution.

A parent claim is skipped as a stale roll-up when a child that was failing when the parent's
latest verdict was recorded has since been retired or become supported: the failure behind
the verdict is gone, so the parent needs a re-audit, not an issue.

A closed issue that names the claim but was closed before its latest verdict does not cover
it: the claim failed again after that issue, so a new issue is filed that links the old one.

``file`` renders every issue body from the ledger, so drafts carry only the judgement: the
title, the resolution (``code``, ``docs`` or ``blocked``), the suggested fix and its reasons.
Every issue gets the ``accepted`` label; a ``blocked`` one also gets ``burndown-blocked``.

``drift`` reads ``claims-mcp recheck --json`` output and lists the candidates whose latest
verdict may be out of date: the claim's source anchor, or an anchor on evidence that the latest
verdict cites, is no longer current at HEAD (any status but ``moved``). It exits 1 when it
finds any. ``--keep`` writes the candidates without them.

Claims that share one fix can be filed as one umbrella issue: a group definition (a draft
with ``group`` and no ``claim_id``) carries the title, resolution and fix, and each member
draft names the group. If an open issue already carries the group's marker, the new members
are appended to its claims table instead of filing another issue.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

OPEN_VERDICTS = ("refuted", "not_enough_info")
RESOLUTIONS = ("code", "docs", "blocked", "retire")
NARRATIVE_TAG = "pr-narrative"
ACCEPTED = "accepted"
BLOCKED = "burndown-blocked"
MARKER = "<!-- claims-to-issues: {id} -->"
GROUP_MARKER = "<!-- claims-to-issues: group {slug} -->"
GROUP_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
BODY_LIMIT = 60000  # GitHub refuses bodies over 65536 characters.
LABELS = {
    ACCEPTED: ("0E8A16", "Triaged and ready to implement"),
    BLOCKED: ("B60205", "Issue burndown could not finish this; needs a human"),
}

Claim = dict[str, Any]
Issue = dict[str, Any]


def latest_verdict(claim: Claim) -> dict[str, Any] | None:
    verdicts = claim.get("verdicts") or []
    return verdicts[-1] if verdicts else None


def is_open_claim(claim: Claim) -> bool:
    """Active, with a latest verdict of refuted or not_enough_info."""
    verdict = latest_verdict(claim)
    return (claim.get("status", {}).get("state") == "active" and verdict is not None
            and verdict.get("verdict") in OPEN_VERDICTS)


def id_pattern(claim_id: str) -> re.Pattern[str]:
    """Matches the id as a whole word, so CLM-043 does not match CLM-0438."""
    return re.compile(r"(?<![\w-])" + re.escape(claim_id) + r"(?![\w-])")


def issues_naming(claim_id: str, issues: list[Issue]) -> list[Issue]:
    pattern = id_pattern(claim_id)
    return [i for i in issues
            if pattern.search(i.get("title") or "") or pattern.search(i.get("body") or "")]


def is_open_issue(issue: Issue) -> bool:
    return str(issue.get("state", "")).upper() == "OPEN"


def coverage(claim: Claim, issues: list[Issue]) -> tuple[str, list[Issue]]:
    """Returns (reason, issues). Reason is "" when nothing covers the claim.

    The issues returned with "" are earlier closed issues for the claim, to link.
    """
    named = issues_naming(claim["id"], issues)
    open_ones = [i for i in named if is_open_issue(i)]
    if open_ones:
        return "open-issue", open_ones
    verdict = latest_verdict(claim) or {}
    verdict_at = str(verdict.get("recorded_at", ""))
    # RFC 3339 UTC timestamps from GitHub and claims-mcp compare correctly as strings,
    # once both are cut to whole seconds.
    after = [i for i in named if str(i.get("closedAt") or "")[:19] >= verdict_at[:19]]
    if after:
        return "awaiting-reaudit", after
    return "", named


def changed_since(child: Claim, when: str) -> bool:
    """True when the child was failing at ``when`` and is now retired or supported."""
    before = [v for v in child.get("verdicts") or [] if str(v.get("recorded_at", "")) <= when]
    if not before or before[-1].get("verdict") not in OPEN_VERDICTS:
        return False
    if child.get("status", {}).get("state") != "active":
        return True
    now = latest_verdict(child) or {}
    return now.get("verdict") == "supported"


def is_stale_rollup(claim: Claim, kids: list[Claim]) -> bool:
    when = str((latest_verdict(claim) or {}).get("recorded_at", ""))
    return any(changed_since(child, when) for child in kids)


def children_index(claims: list[Claim]) -> dict[str, list[Claim]]:
    children: dict[str, list[Claim]] = {}
    for claim in claims:
        for parent in claim.get("derived_from") or []:
            children.setdefault(parent, []).append(claim)
    return children


def find_candidates(ledger: dict[str, Any], issues: list[Issue]) -> tuple[list[Claim], dict[str, list[str]]]:
    """Returns the candidate records and the ids skipped, by reason."""
    claims: list[Claim] = ledger.get("claims") or []
    by_id = {c["id"]: c for c in claims}
    children = children_index(claims)
    skipped: dict[str, list[str]] = {"pr-narrative": [], "open-issue": [], "awaiting-reaudit": [],
                                     "covered-by-children": [], "stale-rollup": []}
    candidates: list[Claim] = []
    for claim in claims:
        if not is_open_claim(claim):
            continue
        if NARRATIVE_TAG in (claim.get("tags") or []):
            skipped["pr-narrative"].append(claim["id"])
            continue
        failing_children = [c["id"] for c in children.get(claim["id"], []) if is_open_claim(c)]
        if failing_children:
            skipped["covered-by-children"].append(claim["id"])
            continue
        if is_stale_rollup(claim, children.get(claim["id"], [])):
            skipped["stale-rollup"].append(claim["id"])
            continue
        reason, related = coverage(claim, issues)
        if reason:
            skipped[reason].append(claim["id"])
            continue
        candidates.append(candidate_record(claim, by_id, related))
    return candidates, skipped


def candidate_record(claim: Claim, by_id: dict[str, Claim], previous: list[Issue]) -> Claim:
    """The claim without seals, with its parents' statements and earlier closed issues."""
    def unsealed(record: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in record.items() if k != "seal"}

    record = unsealed(claim)
    record["evidence"] = [unsealed(e) for e in claim.get("evidence") or []]
    record["verdicts"] = [unsealed(v) for v in claim.get("verdicts") or []]
    record["parents"] = [{"id": p, "statement": by_id[p].get("statement", "")}
                         for p in claim.get("derived_from") or [] if p in by_id]
    record["previous_issues"] = [{"number": i.get("number"), "url": i.get("url"),
                                  "closedAt": i.get("closedAt")} for i in previous]
    verdict = latest_verdict(claim) or {}
    record["suggested_fix"] = extract_fix(str(verdict.get("rationale", "")))
    return record


def extract_fix(rationale: str) -> str:
    """The text after the rationale's "Fix:" marker, or ""."""
    match = re.search(r"\bFix:\s*(.*)", rationale, re.DOTALL)
    return match.group(1).strip() if match else ""


# ---- rendering ---------------------------------------------------------------------------


def anchor_link(anchor: dict[str, Any] | None, repo: str) -> str:
    if not anchor:
        return ""
    if "file" in anchor:
        anchor = anchor["file"]
    if "search" in anchor:
        search = anchor["search"]
        scope = ", ".join(search.get("scope") or [])
        return (f"search `{search.get('pattern', '')}` in {scope or 'the repo'}: "
                f"{search.get('hits', '?')} hits at {str(search.get('commit', ''))[:12]}")
    path = anchor.get("path")
    if not path:
        return ""
    commit = str(anchor.get("commit", ""))
    lines = anchor.get("lines") or {}
    start, end = lines.get("start"), lines.get("end")
    label = f"{path}:{start}-{end}" if start else path
    if not commit:
        return f"`{label}`"
    fragment = f"#L{start}-L{end}" if start else ""
    return f"[`{label}` @ {commit[:12]}](https://github.com/{repo}/blob/{commit}/{path}{fragment})"


def cell(value: Any) -> str:
    """A value safe inside one markdown table cell."""
    return str(value).replace("|", "\\|").replace("\n", " ")


def quote(text: str) -> str:
    return "\n".join("> " + line for line in text.splitlines() or [""])


def render_body(claim: Claim, draft: dict[str, Any], repo: str) -> str:
    verdict = latest_verdict(claim) or {}
    label = verdict.get("verdict", "")
    resolution = draft["resolution"]
    out: list[str] = [MARKER.format(id=claim["id"]), ""]
    if label == "refuted":
        out.append(f"The audit **refuted** claim `{claim['id']}`: the product does not do what "
                   "this part of its specification says. Make the product match the claim.")
    else:
        out.append(f"The audit could not decide claim `{claim['id']}` (**not enough info**). "
                   "Gather the missing evidence first; if it shows the product differs from "
                   "the claim, make the product match the claim.")
    out += ["", "## The claim", "", quote(str(claim.get("statement", ""))), ""]
    rows = [("Kind", claim.get("kind")), ("Level", claim.get("level")),
            ("Integrity level", claim.get("integrity_level")),
            ("Verification method", claim.get("verification_method")),
            ("Source", claim.get("source")),
            ("Source anchor", anchor_link(claim.get("source_anchor"), repo)),
            ("Artifacts", ", ".join(f"`{a}`" for a in claim.get("artifacts") or [])),
            ("Tags", ", ".join(f"`{t}`" for t in claim.get("tags") or []))]
    out += ["| Field | Value |", "|---|---|"]
    out += [f"| {k} | {cell(v)} |" for k, v in rows if v not in (None, "")]
    for parent in claim.get("parents") or []:
        out.append(f"\nDerived from `{parent['id']}`: {parent['statement']}")
    out += ["", f"## What the audit found ({label})", "",
            f"Latest verdict by {verdict.get('auditor', 'unknown')} at "
            f"{verdict.get('recorded_at', 'unknown')}:", "",
            quote(str(verdict.get("rationale", ""))), ""]
    cited = set(verdict.get("evidence_ids") or [])
    evidence = [e for e in claim.get("evidence") or [] if e.get("id") in cited]
    if not evidence:
        evidence = list(claim.get("evidence") or [])
    if evidence:
        out += ["### Evidence", ""]
        for e in evidence:
            where = anchor_link(e.get("anchor"), repo)
            out.append(f"- **{e.get('id')}** ({e.get('kind')}, {e.get('stance')}) "
                       f"`{e.get('locator', '')}`{' — ' + where if where else ''}: {e.get('summary', '')}")
        out.append("")
    out += ["## Suggested fix", "", str(draft["fix"]).strip(), ""]
    if resolution == "docs":
        out += ["### Why this is a documentation change", "",
                str(draft["docs_justification"]).strip(), ""]
    if resolution == "blocked":
        out += [f"## Why this is `{BLOCKED}`", "",
                "Whether the product or its specification should change is in doubt, and "
                "the rule is to ask rather than change the documentation. A person needs to "
                "decide:", "", str(draft["blocked_question"]).strip(), "",
                f"Remove `{BLOCKED}` once the answer is written here, so the burndown can "
                "take the issue.", ""]
    done = draft.get("done_when") or [
        "The product does what the claim states, and a test or other recorded evidence shows it.",
        f"`{claim['id']}` is re-audited in `claims.json` and its latest verdict is `supported`.",
    ]
    out += ["## Done when", ""] + [f"- [ ] {d}" for d in done] + [""]
    previous = claim.get("previous_issues") or []
    if previous:
        links = ", ".join(f"#{p['number']}" for p in previous)
        out += ["## Earlier issues", "",
                f"{links} closed before this verdict, and the claim still fails.", ""]
    out.append("_Filed from the claims ledger by `github-claims-to-issues`._")
    body = "\n".join(out)
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT] + "\n\n…(cut to fit GitHub's limit; read the claim in `claims.json`)"
    return body


def render_title(claim_id: str, title: str) -> str:
    title = title.strip()
    return title if title.startswith(f"[{claim_id}]") else f"[{claim_id}] {title}"


def validate_judgement(draft: dict[str, Any], name: str) -> str:
    """Checks the title, resolution, fix and their reasons, shared by claims and groups."""
    if not str(draft.get("title", "")).strip():
        return f"{name}: empty title"
    if draft.get("resolution") not in RESOLUTIONS:
        return f"{name}: resolution must be one of {', '.join(RESOLUTIONS)}"
    if draft["resolution"] == "retire":
        if not str(draft.get("retire_reason", "")).strip():
            return f"{name}: a retire resolution needs retire_reason (why no product change applies)"
        return ""
    if not str(draft.get("fix", "")).strip():
        return f"{name}: empty fix"
    if draft["resolution"] == "docs" and not str(draft.get("docs_justification", "")).strip():
        return f"{name}: a docs resolution needs docs_justification (why no code change can make the claim true)"
    if draft["resolution"] == "blocked" and not str(draft.get("blocked_question", "")).strip():
        return f"{name}: a blocked resolution needs blocked_question (what a person must decide)"
    done = draft.get("done_when")
    if done is not None and not (isinstance(done, list) and all(isinstance(d, str) for d in done)):
        return f"{name}: done_when must be a list of strings"
    return ""


def is_group_definition(draft: dict[str, Any]) -> bool:
    return "claim_id" not in draft and "group" in draft


def validate_draft(draft: dict[str, Any], candidates: dict[str, Claim],
                   groups: set[str] | None = None) -> str:
    """Returns "" if the draft is usable, otherwise what is wrong with it.

    ``groups`` is the set of defined group slugs; a member draft must name one of them.
    """
    if is_group_definition(draft):
        slug = str(draft.get("group", ""))
        if not GROUP_SLUG.match(slug):
            return f"group {slug!r}: slug must be lowercase letters, digits and hyphens"
        if draft.get("resolution") == "retire":
            return f"group {slug}: a group cannot be retired; leave its claims out of the group"
        return validate_judgement(draft, f"group {slug}")
    cid = draft.get("claim_id")
    if cid not in candidates:
        return f"claim_id {cid!r} is not a candidate"
    if "group" in draft:
        if draft["group"] not in (groups or set()):
            return f"{cid}: group {draft['group']!r} is not defined"
        if not str(draft.get("title", "")).strip():
            return f"{cid}: empty title (the gap, shown in the group's table)"
        return ""
    return validate_judgement(draft, str(cid))


def validate_drafts(drafts: list[dict[str, Any]], candidates: dict[str, Claim]) -> list[str]:
    groups = [str(d.get("group")) for d in drafts if is_group_definition(d)]
    errors = [e for e in (validate_draft(d, candidates, set(groups)) for d in drafts) if e]
    errors += [f"group {g}: defined twice" for g in sorted(set(groups)) if groups.count(g) > 1]
    ids = [str(d.get("claim_id")) for d in drafts if not is_group_definition(d)]
    errors += [f"{i}: drafted twice" for i in sorted(set(ids)) if ids.count(i) > 1]
    return errors


def group_rows(members: list[tuple[Claim, dict[str, Any]]]) -> list[str]:
    rows = []
    for claim, draft in members:
        verdict = (latest_verdict(claim) or {}).get("verdict", "")
        statement = str(claim.get("statement", ""))
        if len(statement) > 240:
            statement = statement[:237] + "..."
        rows.append(f"| `{claim['id']}` | {verdict} | {cell(statement)} | {cell(draft['title'])} | "
                    f"{cell(str(claim.get('source') or '')[:120])} |")
    return rows


TABLE_HEAD = ["| Claim | Verdict | Statement | Gap | Source |", "|---|---|---|---|---|"]


def render_group_body(group: dict[str, Any], members: list[tuple[Claim, dict[str, Any]]]) -> str:
    out: list[str] = [GROUP_MARKER.format(slug=group["group"]), ""]
    summary = str(group.get("summary", "")).strip() or (
        f"{len(members)} claims in `claims.json` are refuted or not enough info and share one fix, "
        "so they are tracked together.")
    out += [summary, "", "## Suggested fix", "", str(group["fix"]).strip(), ""]
    if group["resolution"] == "docs":
        out += ["### Why this is a documentation change", "",
                str(group["docs_justification"]).strip(), ""]
    if group["resolution"] == "blocked":
        out += [f"## Why this is `{BLOCKED}`", "",
                "Whether the product or its specification should change is in doubt. A person "
                "needs to decide:", "", str(group["blocked_question"]).strip(), "",
                f"Remove `{BLOCKED}` once the answer is written here.", ""]
    done = group.get("done_when") or [
        "The product does what these claims state, and tests or other recorded evidence show it.",
        "Each claim below is re-audited in `claims.json` and its latest verdict is `supported`.",
    ]
    out += ["## Done when", ""] + [f"- [ ] {d}" for d in done] + [""]
    out += ["## Claims covered", ""] + TABLE_HEAD + group_rows(members) + [""]
    out.append("_Filed from the claims ledger by `github-claims-to-issues` as one umbrella issue._")
    body = "\n".join(out)
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT] + "\n\n…(cut to fit GitHub's limit; the claim ids are in `claims.json`)"
    return body


def open_group_issue(slug: str, issues: list[Issue]) -> Issue | None:
    marker = GROUP_MARKER.format(slug=slug)
    for issue in issues:
        if is_open_issue(issue) and marker in (issue.get("body") or ""):
            return issue
    return None


def append_to_group_body(body: str, members: list[tuple[Claim, dict[str, Any]]]) -> str:
    return (body.rstrip() + "\n\n## More claims covered\n\n"
            + "\n".join(TABLE_HEAD + group_rows(members)) + "\n")


# ---- gh ----------------------------------------------------------------------------------


def gh(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], input=stdin, text=True, capture_output=True, check=False)


def ensure_labels(repo: str) -> None:
    for name, (color, description) in LABELS.items():
        gh(["label", "create", name, "-R", repo, "--color", color, "--description", description])


def create_issue(repo: str, title: str, body: str, labels: list[str]) -> str:
    args = ["issue", "create", "-R", repo, "--title", title, "--body-file", "-"]
    for label in labels:
        args += ["--label", label]
    result = gh(args, stdin=body)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "gh issue create failed")
    return result.stdout.strip().splitlines()[-1]


def edit_issue_body(repo: str, number: int, body: str) -> None:
    result = gh(["issue", "edit", str(number), "-R", repo, "--body-file", "-"], stdin=body)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "gh issue edit failed")


# ---- commands ----------------------------------------------------------------------------


def load_json(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def cmd_candidates(args: argparse.Namespace) -> int:
    ledger = load_json(args.ledger)
    issues = load_json(args.issues)
    candidates, skipped = find_candidates(ledger, issues)
    Path(args.out).write_text(json.dumps(candidates, indent=1), encoding="utf-8")
    counts: dict[str, int] = {}
    for c in candidates:
        verdict = (latest_verdict(c) or {}).get("verdict", "")
        counts[verdict] = counts.get(verdict, 0) + 1
    print(f"to file: {len(candidates)} "
          f"(refuted {counts.get('refuted', 0)}, not_enough_info {counts.get('not_enough_info', 0)})")
    for reason, ids in skipped.items():
        print(f"skipped {reason}: {len(ids)}" + (f" ({', '.join(ids)})" if ids else ""))
    print(f"wrote {args.out}")
    return 0


def drifted(recheck: dict[str, Any], candidates: list[Claim]) -> dict[str, list[dict[str, Any]]]:
    """Candidate id -> the recheck items that put its latest verdict in doubt."""
    by_id = {c["id"]: c for c in candidates}
    out: dict[str, list[dict[str, Any]]] = {}
    for item in recheck.get("items") or []:
        claim = by_id.get(str(item.get("claim")))
        if claim is None or item.get("status") in ("moved", "current"):
            continue
        cited = set((latest_verdict(claim) or {}).get("evidence_ids") or [])
        if item.get("role") == "source" or item.get("evidence") in cited:
            out.setdefault(claim["id"], []).append(item)
    return out


def cmd_drift(args: argparse.Namespace) -> int:
    candidates: list[Claim] = load_json(args.candidates)
    found = drifted(load_json(args.recheck), candidates)
    for cid, items in found.items():
        print(f"{cid}:")
        for item in items:
            what = item.get("evidence") or item.get("role")
            print(f"  {what} {item.get('status')}: {item.get('anchor')}: {item.get('detail', '')}")
    print(f"{len(found)} of {len(candidates)} candidates have a verdict that may be out of date")
    if args.keep:
        kept = [c for c in candidates if c["id"] not in found]
        Path(args.keep).write_text(json.dumps(kept, indent=1), encoding="utf-8")
        print(f"wrote {len(kept)} candidates to {args.keep}")
    return 1 if found else 0


class Filer:
    """Files or previews issues, keeping results.json current after every issue."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.repo: str = args.repo
        self.dry_run: bool = args.dry_run
        self.issues: list[Issue] = load_json(args.issues)
        self.results_path = Path(args.results)
        self.results: dict[str, str] = (json.loads(self.results_path.read_text(encoding="utf-8"))
                                        if self.results_path.exists() else {})
        self.tally = {"filed": 0, "appended": 0, "skipped": 0, "failed": 0}
        self.retire: list[dict[str, str]] = []

    def record(self, key: str, url: str) -> None:
        self.results[key] = url
        self.results_path.write_text(json.dumps(self.results, indent=1), encoding="utf-8")

    def uncovered(self, claim: Claim) -> bool:
        cid = claim["id"]
        if cid in self.results:
            print(f"{cid}: already filed this run as {self.results[cid]}")
        elif coverage(claim, self.issues)[0]:
            print(f"{cid}: skipped, {coverage(claim, self.issues)[0]} in the fresh issue list")
        else:
            return True
        self.tally["skipped"] += 1
        return False

    def create(self, key: str, title: str, body: str, resolution: str) -> str:
        labels = [ACCEPTED] + ([BLOCKED] if resolution == "blocked" else [])
        if self.dry_run:
            print(f"{key}: would file [{', '.join(labels)}] {title} ({len(body)} chars)")
            self.tally["filed"] += 1
            return ""
        try:
            url = create_issue(self.repo, title, body, labels)
        except RuntimeError as err:
            print(f"{key}: FAILED: {err}", file=sys.stderr)
            self.tally["failed"] += 1
            return ""
        self.record(key, url)
        print(f"{key}: {url}")
        self.tally["filed"] += 1
        return url

    def file_claim(self, claim: Claim, draft: dict[str, Any]) -> None:
        if draft["resolution"] == "retire":
            self.retire.append({"claim_id": claim["id"], "reason": str(draft["retire_reason"]).strip()})
            print(f"{claim['id']}: not filed; retire: {str(draft['retire_reason']).strip()}")
            return
        if self.uncovered(claim):
            self.create(claim["id"], render_title(claim["id"], draft["title"]),
                        render_body(claim, draft, self.repo), draft["resolution"])

    def file_group(self, group: dict[str, Any], members: list[tuple[Claim, dict[str, Any]]]) -> None:
        slug = group["group"]
        members = [(c, d) for c, d in members if self.uncovered(c)]
        if not members:
            print(f"group {slug}: no members left to file")
            return
        existing = open_group_issue(slug, self.issues)
        url = self.results.get(f"group:{slug}", "")
        if existing is None and not url:
            url = self.create(f"group:{slug}", str(group["title"]).strip(),
                              render_group_body(group, members), group["resolution"])
        else:
            if existing is None:
                print(f"group {slug}: filed earlier this run as {url}; rerun after refreshing "
                      "issues.json to append", file=sys.stderr)
                self.tally["failed"] += 1
                return
            url = str(existing.get("url", ""))
            if self.dry_run:
                print(f"group {slug}: would append {len(members)} claims to #{existing['number']}")
            else:
                try:
                    body = append_to_group_body(str(existing.get("body") or ""), members)
                    edit_issue_body(self.repo, int(existing["number"]), body)
                    existing["body"] = body
                except RuntimeError as err:
                    print(f"group {slug}: FAILED to append: {err}", file=sys.stderr)
                    self.tally["failed"] += 1
                    return
                print(f"group {slug}: appended {len(members)} claims to {url}")
            self.tally["appended"] += 1
        if url:
            for claim, _ in members:
                self.record(claim["id"], url)


def cmd_file(args: argparse.Namespace) -> int:
    candidates = {c["id"]: c for c in load_json(args.candidates)}
    drafts: list[dict[str, Any]] = []
    for path in args.drafts:
        drafts += load_json(path)
    errors = validate_drafts(drafts, candidates)
    if errors:
        print("drafts rejected; nothing filed:", *errors, sep="\n  ", file=sys.stderr)
        return 2
    filer = Filer(args)
    if not args.dry_run:
        ensure_labels(args.repo)
    for draft in drafts:
        if is_group_definition(draft):
            members = [(candidates[d["claim_id"]], d) for d in drafts
                       if not is_group_definition(d) and d.get("group") == draft["group"]]
            filer.file_group(draft, members)
        elif "group" not in draft:
            filer.file_claim(candidates[draft["claim_id"]], draft)
    t = filer.tally
    if args.retire_out:
        Path(args.retire_out).write_text(json.dumps(filer.retire, indent=1), encoding="utf-8")
    verb = "would file" if args.dry_run else "filed"
    print(f"{verb} {t['filed']}, appended to {t['appended']} group issues, "
          f"skipped {t['skipped']}, failed {t['failed']}, to retire {len(filer.retire)}")
    return 1 if t["failed"] else 0


def cmd_render(args: argparse.Namespace) -> int:
    """Print one draft's (or one group's) title and body, to check how it will look."""
    candidates = {c["id"]: c for c in load_json(args.candidates)}
    drafts = [d for path in args.drafts for d in load_json(path)]
    errors = validate_drafts(drafts, candidates)
    if errors:
        print(*errors, sep="\n", file=sys.stderr)
        return 2
    if args.claim.startswith("group:"):
        slug = args.claim.split(":", 1)[1]
        group = next((d for d in drafts if is_group_definition(d) and d["group"] == slug), None)
        if group is None:
            print(f"no group {slug}", file=sys.stderr)
            return 2
        members = [(candidates[d["claim_id"]], d) for d in drafts
                   if not is_group_definition(d) and d.get("group") == slug]
        print(str(group["title"]).strip())
        print()
        print(render_group_body(group, members))
        return 0
    found = [d for d in drafts if d.get("claim_id") == args.claim]
    if not found:
        print(f"no draft for {args.claim}", file=sys.stderr)
        return 2
    if found[0].get("resolution") == "retire":
        print(f"{args.claim} is drafted to retire, not file: {found[0].get('retire_reason', '')}")
        return 0
    if "group" in found[0]:
        print(f"{args.claim} is filed in group {found[0]['group']}; render group:{found[0]['group']}",
              file=sys.stderr)
        return 2
    print(render_title(args.claim, found[0]["title"]))
    print()
    print(render_body(candidates[args.claim], found[0], args.repo))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("candidates", help="list the claims that need an issue")
    c.add_argument("--ledger", required=True)
    c.add_argument("--issues", required=True)
    c.add_argument("--out", required=True)
    c.set_defaults(func=cmd_candidates)
    d = sub.add_parser("drift", help="list candidates whose verdict recheck puts in doubt")
    d.add_argument("--recheck", required=True, help="output of claims-mcp recheck --json")
    d.add_argument("--candidates", required=True)
    d.add_argument("--keep", help="write the candidates without the drifted ones here")
    d.set_defaults(func=cmd_drift)
    f = sub.add_parser("file", help="file one issue per draft")
    f.add_argument("--repo", required=True)
    f.add_argument("--candidates", required=True)
    f.add_argument("--drafts", required=True, nargs="+")
    f.add_argument("--issues", required=True)
    f.add_argument("--results", required=True)
    f.add_argument("--dry-run", action="store_true")
    f.add_argument("--retire-out", help="write the claims drafted as retire here (JSON)")
    f.set_defaults(func=cmd_file)
    r = sub.add_parser("render", help="print one draft's (or group:SLUG's) title and body")
    r.add_argument("--repo", required=True)
    r.add_argument("--candidates", required=True)
    r.add_argument("--drafts", required=True, nargs="+")
    r.add_argument("--claim", required=True)
    r.set_defaults(func=cmd_render)
    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
