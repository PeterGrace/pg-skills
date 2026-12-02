#!/usr/bin/env python3
"""Turn a claims-mcp ledger's refuted and not_enough_info claims into GitHub issues.

Two steps, with the drafting in between done by the agent:

    claims_to_issues.py candidates --ledger claims.json --issues issues.json --out candidates.json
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

A closed issue that names the claim but was closed before its latest verdict does not cover
it: the claim failed again after that issue, so a new issue is filed that links the old one.

``file`` renders every issue body from the ledger, so drafts carry only the judgement: the
title, the resolution (``code``, ``docs`` or ``blocked``), the suggested fix and its reasons.
Every issue gets the ``accepted`` label; a ``blocked`` one also gets ``burndown-blocked``.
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
RESOLUTIONS = ("code", "docs", "blocked")
ACCEPTED = "accepted"
BLOCKED = "burndown-blocked"
MARKER = "<!-- claims-to-issues: {id} -->"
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
    skipped: dict[str, list[str]] = {"open-issue": [], "awaiting-reaudit": [], "covered-by-children": []}
    candidates: list[Claim] = []
    for claim in claims:
        if not is_open_claim(claim):
            continue
        failing_children = [c["id"] for c in children.get(claim["id"], []) if is_open_claim(c)]
        if failing_children:
            skipped["covered-by-children"].append(claim["id"])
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


def validate_draft(draft: dict[str, Any], candidates: dict[str, Claim]) -> str:
    """Returns "" if the draft is usable, otherwise what is wrong with it."""
    cid = draft.get("claim_id")
    if cid not in candidates:
        return f"claim_id {cid!r} is not a candidate"
    if not str(draft.get("title", "")).strip():
        return f"{cid}: empty title"
    if draft.get("resolution") not in RESOLUTIONS:
        return f"{cid}: resolution must be one of {', '.join(RESOLUTIONS)}"
    if not str(draft.get("fix", "")).strip():
        return f"{cid}: empty fix"
    if draft["resolution"] == "docs" and not str(draft.get("docs_justification", "")).strip():
        return f"{cid}: a docs resolution needs docs_justification (why no code change can make the claim true)"
    if draft["resolution"] == "blocked" and not str(draft.get("blocked_question", "")).strip():
        return f"{cid}: a blocked resolution needs blocked_question (what a person must decide)"
    done = draft.get("done_when")
    if done is not None and not (isinstance(done, list) and all(isinstance(d, str) for d in done)):
        return f"{cid}: done_when must be a list of strings"
    return ""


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


def cmd_file(args: argparse.Namespace) -> int:
    candidates = {c["id"]: c for c in load_json(args.candidates)}
    drafts: list[dict[str, Any]] = []
    for path in args.drafts:
        drafts += load_json(path)
    errors = [e for e in (validate_draft(d, candidates) for d in drafts) if e]
    seen: set[str] = set()
    for d in drafts:
        if d.get("claim_id") in seen:
            errors.append(f"{d.get('claim_id')}: drafted twice")
        seen.add(str(d.get("claim_id")))
    if errors:
        print("drafts rejected; nothing filed:", *errors, sep="\n  ", file=sys.stderr)
        return 2
    issues = load_json(args.issues)
    results_path = Path(args.results)
    results: dict[str, str] = (json.loads(results_path.read_text(encoding="utf-8"))
                               if results_path.exists() else {})
    if not args.dry_run:
        ensure_labels(args.repo)
    tally = {"filed": 0, "skipped": 0, "failed": 0}
    for draft in drafts:
        cid = draft["claim_id"]
        if cid in results:
            print(f"{cid}: already filed this run as {results[cid]}")
            tally["skipped"] += 1
            continue
        claim = candidates[cid]
        reason, _ = coverage(claim, issues)
        if reason:
            print(f"{cid}: skipped, {reason} in the fresh issue list")
            tally["skipped"] += 1
            continue
        title = render_title(cid, draft["title"])
        body = render_body(claim, draft, args.repo)
        labels = [ACCEPTED] + ([BLOCKED] if draft["resolution"] == "blocked" else [])
        if args.dry_run:
            print(f"{cid}: would file [{', '.join(labels)}] {title} ({len(body)} chars)")
            tally["filed"] += 1
            continue
        try:
            url = create_issue(args.repo, title, body, labels)
        except RuntimeError as err:
            print(f"{cid}: FAILED: {err}", file=sys.stderr)
            tally["failed"] += 1
            continue
        results[cid] = url
        results_path.write_text(json.dumps(results, indent=1), encoding="utf-8")
        print(f"{cid}: {url}")
        tally["filed"] += 1
    verb = "would file" if args.dry_run else "filed"
    print(f"{verb} {tally['filed']}, skipped {tally['skipped']}, failed {tally['failed']}")
    return 1 if tally["failed"] else 0


def cmd_render(args: argparse.Namespace) -> int:
    """Print one draft's title and body, to check how it will look."""
    candidates = {c["id"]: c for c in load_json(args.candidates)}
    drafts = [d for path in args.drafts for d in load_json(path) if d.get("claim_id") == args.claim]
    if not drafts:
        print(f"no draft for {args.claim}", file=sys.stderr)
        return 2
    error = validate_draft(drafts[0], candidates)
    if error:
        print(error, file=sys.stderr)
        return 2
    print(render_title(args.claim, drafts[0]["title"]))
    print()
    print(render_body(candidates[args.claim], drafts[0], args.repo))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("candidates", help="list the claims that need an issue")
    c.add_argument("--ledger", required=True)
    c.add_argument("--issues", required=True)
    c.add_argument("--out", required=True)
    c.set_defaults(func=cmd_candidates)
    f = sub.add_parser("file", help="file one issue per draft")
    f.add_argument("--repo", required=True)
    f.add_argument("--candidates", required=True)
    f.add_argument("--drafts", required=True, nargs="+")
    f.add_argument("--issues", required=True)
    f.add_argument("--results", required=True)
    f.add_argument("--dry-run", action="store_true")
    f.set_defaults(func=cmd_file)
    r = sub.add_parser("render", help="print one draft's title and body")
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
