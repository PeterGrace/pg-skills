"""Tests for the github-claims-to-issues skill's claims_to_issues.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

SCRIPT = (Path(__file__).resolve().parents[2] / "plugins" / "github-workflows" / "skills"
          / "github-claims-to-issues" / "scripts" / "claims_to_issues.py")


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("claims_to_issues", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cti = load()

VERDICT_AT = "2026-11-26T13:14:48.480214789Z"


def claim(cid: str, verdict: str | None = "refuted", state: str = "active",
          parents: list[str] | None = None, at: str = VERDICT_AT,
          rationale: str = "It does not. Fix: change the lock order.") -> dict[str, Any]:
    verdicts = [] if verdict is None else [
        {"verdict": "supported", "rationale": "ok", "recorded_at": "2026-11-01T00:00:00Z",
         "evidence_ids": [], "seal": {}},
        {"verdict": verdict, "rationale": rationale, "auditor": "claude-sonnet-5-5",
         "evidence_ids": ["EVD-2"], "recorded_at": at, "seal": {"mac": "x"}},
    ]
    return {
        "id": cid, "statement": f"{cid} statement", "kind": "behavior", "level": "component",
        "integrity_level": 3, "verification_method": "test", "source": "PR #1",
        "derived_from": parents or [], "artifacts": ["src/a.rs"], "tags": ["t"],
        "status": {"state": state},
        "evidence": [
            {"id": "EVD-1", "kind": "inspection", "locator": "src/a.rs:1", "summary": "old",
             "stance": "supports", "seal": {}},
            {"id": "EVD-2", "kind": "inspection", "locator": "src/a.rs:10-20", "summary": "refutes it",
             "stance": "refutes", "seal": {},
             "anchor": {"file": {"path": "src/a.rs", "lines": {"start": 10, "end": 20},
                                 "commit": "abcdef0123456789"}}},
        ],
        "verdicts": verdicts, "seal": {"mac": "y"},
    }


def issue(number: int, text: str, state: str = "OPEN", closed: str | None = None) -> dict[str, Any]:
    return {"number": number, "title": "t", "body": text, "state": state, "closedAt": closed,
            "url": f"https://github.com/o/r/issues/{number}"}


class CandidateTests(unittest.TestCase):
    def ids(self, claims: list[dict[str, Any]], issues: list[dict[str, Any]]) -> list[str]:
        candidates, _ = cti.find_candidates({"claims": claims}, issues)
        return [c["id"] for c in candidates]

    def test_takes_active_refuted_and_nei_only(self) -> None:
        claims = [claim("CLM-1"), claim("CLM-2", "not_enough_info"), claim("CLM-3", "supported"),
                  claim("CLM-4", state="retired"), claim("CLM-5", None)]
        self.assertEqual(self.ids(claims, []), ["CLM-1", "CLM-2"])

    def test_latest_verdict_decides(self) -> None:
        c = claim("CLM-1")
        c["verdicts"].reverse()  # now supported is the latest
        self.assertEqual(self.ids([c], []), [])

    def test_open_issue_covers(self) -> None:
        _, skipped = cti.find_candidates({"claims": [claim("CLM-1")]}, [issue(5, "see CLM-1.")])
        self.assertEqual(skipped["open-issue"], ["CLM-1"])

    def test_id_matches_whole_word_only(self) -> None:
        issues = [issue(5, "CLM-10 and CLM-1a and XCLM-1 and CLM-1-b")]
        self.assertEqual(self.ids([claim("CLM-1")], issues), ["CLM-1"])

    def test_title_counts(self) -> None:
        i = issue(5, "")
        i["title"] = "[CLM-1] fix it"
        self.assertEqual(self.ids([claim("CLM-1")], [i]), [])

    def test_closed_after_verdict_awaits_reaudit(self) -> None:
        issues = [issue(5, "CLM-1", "CLOSED", "2026-11-27T00:00:00Z")]
        candidates, skipped = cti.find_candidates({"claims": [claim("CLM-1")]}, issues)
        self.assertEqual(candidates, [])
        self.assertEqual(skipped["awaiting-reaudit"], ["CLM-1"])

    def test_closed_before_verdict_files_again_and_links(self) -> None:
        issues = [issue(5, "CLM-1", "CLOSED", "2026-11-20T00:00:00Z")]
        candidates, _ = cti.find_candidates({"claims": [claim("CLM-1")]}, issues)
        self.assertEqual([p["number"] for p in candidates[0]["previous_issues"]], [5])

    def test_parent_with_failing_child_is_covered(self) -> None:
        claims = [claim("CLM-1"), claim("CLM-2", parents=["CLM-1"]),
                  claim("CLM-3"), claim("CLM-4", "supported", parents=["CLM-3"]),
                  claim("CLM-5"), claim("CLM-6", state="retired", parents=["CLM-5"])]
        candidates, skipped = cti.find_candidates({"claims": claims}, [])
        self.assertEqual([c["id"] for c in candidates], ["CLM-2", "CLM-3", "CLM-5"])
        self.assertEqual(skipped["covered-by-children"], ["CLM-1"])
        self.assertEqual(candidates[0]["parents"], [{"id": "CLM-1", "statement": "CLM-1 statement"}])

    def test_record_drops_seals_and_extracts_fix(self) -> None:
        candidates, _ = cti.find_candidates({"claims": [claim("CLM-1")]}, [])
        record = candidates[0]
        self.assertNotIn("seal", record)
        self.assertTrue(all("seal" not in e for e in record["evidence"] + record["verdicts"]))
        self.assertEqual(record["suggested_fix"], "change the lock order.")
        self.assertEqual(cti.extract_fix("no marker"), "")


def draft(cid: str = "CLM-1", **over: Any) -> dict[str, Any]:
    d: dict[str, Any] = {"claim_id": cid, "title": "lock order is wrong", "resolution": "code",
                         "fix": "Reorder the locks in `begin_entitlement`."}
    d.update(over)
    return d


class DraftTests(unittest.TestCase):
    def setUp(self) -> None:
        candidates, _ = cti.find_candidates({"claims": [claim("CLM-1")]}, [])
        self.candidates = {c["id"]: c for c in candidates}

    def test_valid(self) -> None:
        self.assertEqual(cti.validate_draft(draft(), self.candidates), "")

    def test_rejections(self) -> None:
        bad = [draft("CLM-9"), draft(title=" "), draft(resolution="maybe"), draft(fix=""),
               draft(resolution="docs"), draft(resolution="blocked"), draft(done_when="x")]
        for d in bad:
            self.assertNotEqual(cti.validate_draft(d, self.candidates), "", d)

    def test_title_prefix_once(self) -> None:
        self.assertEqual(cti.render_title("CLM-1", "x"), "[CLM-1] x")
        self.assertEqual(cti.render_title("CLM-1", "[CLM-1] x"), "[CLM-1] x")

    def test_body(self) -> None:
        body = cti.render_body(self.candidates["CLM-1"], draft(), "o/r")
        self.assertTrue(body.startswith("<!-- claims-to-issues: CLM-1 -->"))
        self.assertIn("> CLM-1 statement", body)
        self.assertIn("https://github.com/o/r/blob/abcdef0123456789/src/a.rs#L10-L20", body)
        self.assertIn("**EVD-2**", body)
        self.assertNotIn("**EVD-1**", body)  # only evidence the latest verdict cites
        self.assertIn("Reorder the locks", body)
        self.assertIn("re-audited", body)
        self.assertNotIn("burndown-blocked", body)

    def test_blocked_and_docs_sections(self) -> None:
        blocked = cti.render_body(self.candidates["CLM-1"],
                                  draft(resolution="blocked", blocked_question="Which order?"), "o/r")
        self.assertIn("## Why this is `burndown-blocked`", blocked)
        self.assertIn("Which order?", blocked)
        docs = cti.render_body(self.candidates["CLM-1"],
                               draft(resolution="docs", docs_justification="Link only."), "o/r")
        self.assertIn("Why this is a documentation change", docs)

    def test_table_cells_escape_pipes(self) -> None:
        c = dict(self.candidates["CLM-1"], source="a | b\nc")
        self.assertIn("| Source | a \\| b c |", cti.render_body(c, draft(), "o/r"))


class FileTests(unittest.TestCase):
    def run_file(self, drafts: list[dict[str, Any]], issues: list[dict[str, Any]],
                 dry: bool = False, results: dict[str, str] | None = None) -> tuple[int, list[list[str]], str]:
        calls: list[list[str]] = []

        def fake_gh(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            out = "https://github.com/o/r/issues/99\n" if args[:2] == ["issue", "create"] else ""
            return subprocess.CompletedProcess(args, 0, out, "")

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            candidates, _ = cti.find_candidates({"claims": [claim("CLM-1"), claim("CLM-2")]}, [])
            (d / "c.json").write_text(json.dumps(candidates))
            (d / "d.json").write_text(json.dumps(drafts))
            (d / "i.json").write_text(json.dumps(issues))
            if results is not None:
                (d / "r.json").write_text(json.dumps(results))
            argv = ["file", "--repo", "o/r", "--candidates", str(d / "c.json"), "--drafts",
                    str(d / "d.json"), "--issues", str(d / "i.json"), "--results", str(d / "r.json")]
            if dry:
                argv.append("--dry-run")
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(cti, "gh", fake_gh), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                code = cti.main(argv)
            return code, calls, out.getvalue() + err.getvalue()

    def test_files_with_labels(self) -> None:
        code, calls, _ = self.run_file(
            [draft("CLM-1"), draft("CLM-2", resolution="blocked", blocked_question="Q?")], [])
        self.assertEqual(code, 0)
        creates = [c for c in calls if c[:2] == ["issue", "create"]]
        self.assertEqual(len(creates), 2)
        self.assertEqual([a for a in creates[0] if a in ("accepted", "burndown-blocked")], ["accepted"])
        self.assertEqual([a for a in creates[1] if a in ("accepted", "burndown-blocked")],
                         ["accepted", "burndown-blocked"])
        self.assertIn("[CLM-1] lock order is wrong", creates[0])

    def test_dry_run_calls_nothing(self) -> None:
        code, calls, out = self.run_file([draft("CLM-1")], [], dry=True)
        self.assertEqual((code, calls), (0, []))
        self.assertIn("would file", out)

    def test_bad_draft_files_nothing(self) -> None:
        code, calls, _ = self.run_file([draft("CLM-1"), draft("CLM-2", fix="")], [])
        self.assertEqual((code, calls), (2, []))

    def test_duplicate_draft_rejected(self) -> None:
        code, calls, _ = self.run_file([draft("CLM-1"), draft("CLM-1")], [])
        self.assertEqual((code, calls), (2, []))

    def test_skips_newly_covered_and_already_filed(self) -> None:
        code, calls, _ = self.run_file([draft("CLM-1"), draft("CLM-2")], [issue(7, "CLM-1")],
                                       results={"CLM-2": "https://github.com/o/r/issues/8"})
        self.assertEqual(code, 0)
        self.assertEqual([c for c in calls if c[:2] == ["issue", "create"]], [])


if __name__ == "__main__":
    unittest.main()
