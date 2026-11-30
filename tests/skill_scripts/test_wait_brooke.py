"""Tests for github-issue-burndown's wait-brooke.sh, run against a stub gh and a no-op sleep."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[2] / "plugins" / "github-workflows" / "skills"
          / "github-issue-burndown" / "scripts" / "wait-brooke.sh")

# Stub gh. Each compare call takes the next line of $COMPARE ("fail" or a behind_by count;
# the last line repeats). A failed call prints GitHub's error body to stdout and exits 1, as
# the real gh does. Reviews appear once $REVIEW_AFTER compare calls have been answered.
# Every /prrb is appended to $LOG.
GH = r"""#!/usr/bin/env bash
count() { local n; n=$(cat "$STATE/$1" 2>/dev/null || echo 0); echo $((n + 1)) > "$STATE/$1"; echo "$n"; }
case "$*" in
    "api repos/o/r/pulls/7 --jq .head.sha") echo abc123 ;;
    "api repos/o/r/pulls/7 --jq .base.ref") echo main ;;
    "api --paginate repos/o/r/pulls/7/reviews"*)
        done=$(cat "$STATE/compare" 2>/dev/null || echo 0)
        [ "$done" -ge "${REVIEW_AFTER:-999}" ] && echo 42 ;;
    "pr view 7 -R o/r --json mergeStateStatus --jq .mergeStateStatus") echo "$MERGE_STATE" ;;
    "api repos/o/r/compare/main...abc123 --jq .behind_by")
        n=$(count compare)
        answer=$(sed -n "$((n + 1))p" "$COMPARE"); [ -n "$answer" ] || answer=$(tail -1 "$COMPARE")
        if [ "$answer" = fail ]; then
            echo '{"message":"Not Found","status":"404"}'; echo "gh: Not Found (HTTP 404)" >&2; exit 1
        fi
        echo "$answer" ;;
    "pr comment 7 -R o/r --body /prrb") echo prrb >> "$LOG" ;;
    "api repos/o/r/issues/7/reactions"*) echo 1 ;;
    *) echo "unexpected gh call: $*" >&2; exit 9 ;;
esac
"""


class WaitBrookeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.tmp / "state").mkdir()
        for name, body in (("gh", GH), ("sleep", "#!/usr/bin/env bash\n")):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.log = self.tmp / "prrb.log"
        self.log.touch()

    def run_script(self, compare: list[str], merge_state: str = "CLEAN",
                   review_after: int | None = None,
                   *extra: str) -> subprocess.CompletedProcess[str]:
        answers = self.tmp / "compare.txt"
        answers.write_text("\n".join(compare) + "\n")
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "COMPARE": str(answers),
               "MERGE_STATE": merge_state, "STATE": str(self.tmp / "state"), "LOG": str(self.log)}
        if review_after is not None:
            env["REVIEW_AFTER"] = str(review_after)
        return subprocess.run([str(SCRIPT), "o/r", "7", *extra], capture_output=True, text=True,
                              env=env, check=False, timeout=30)

    def last_line(self, result: subprocess.CompletedProcess[str]) -> str:
        return result.stdout.strip().splitlines()[-1]

    def test_a_compare_call_that_keeps_failing_is_an_error_not_a_clean_branch(self) -> None:
        result = self.run_script(["fail"], "CLEAN", None, "--request")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(self.last_line(result).startswith("ERROR cannot tell whether abc123"))
        self.assertNotIn("integer", result.stderr)
        self.assertEqual(self.log.read_text(), "", "no /prrb while staleness is unknown")
        self.assertEqual((self.tmp / "state" / "compare").read_text().strip(), "3")

    def test_a_compare_answer_that_is_not_a_number_is_an_error_not_a_clean_branch(self) -> None:
        result = self.run_script(["null"], "CLEAN", None, "--request")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(self.last_line(result).startswith("ERROR cannot tell whether abc123"))
        self.assertEqual(self.log.read_text(), "", "no /prrb while staleness is unknown")
        self.assertEqual((self.tmp / "state" / "compare").read_text().strip(), "3")

    def test_a_failed_compare_call_is_retried_and_a_stale_branch_still_found(self) -> None:
        result = self.run_script(["fail", "2"])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertEqual(self.last_line(result), "STALE abc123 (CLEAN, 2 behind main)")

    def test_dirty_is_stale_even_when_the_compare_call_fails(self) -> None:
        result = self.run_script(["fail"], "DIRTY")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertEqual(self.last_line(result), "STALE abc123 (DIRTY)")

    def test_an_up_to_date_branch_gets_its_request_and_then_its_review(self) -> None:
        result = self.run_script(["fail", "0"], "CLEAN", 2, "--request")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.last_line(result), "REVIEWED 42 abc123")
        self.assertEqual(self.log.read_text(), "prrb\n", "/prrb once the compare call worked")


if __name__ == "__main__":
    unittest.main()
