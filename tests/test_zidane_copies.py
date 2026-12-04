"""zidane-workflows ships copies of github-workflows scripts; they must not drift."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / "plugins" / "github-workflows" / "skills"
ZIDANE = ROOT / "plugins" / "zidane-workflows" / "skills"

# (original under github-workflows, copy under zidane-workflows)
COPIES = [
    *[(f"github-issue-burndown/scripts/{name}", f"zidane-github-issue-burndown/scripts/{name}")
      for name in ("brooke-ok.sh", "brooke-security.sh", "merge-if-ready.sh", "next-issue.sh",
                   "wait-brooke.sh")],
    *[(f"github-issue-burndown/scripts/{name}",
       f"zidane-github-epic-to-merged-prs/scripts/{name}")
      for name in ("brooke-security.sh", "wait-brooke.sh")],
    ("github-claims-to-issues/scripts/claims_to_issues.py",
     "zidane-github-claims-to-issues/scripts/claims_to_issues.py"),
    ("github-claims-to-issues/references/drafting.md",
     "zidane-github-claims-to-issues/references/drafting.md"),
    ("github-claims-to-issues/references/groups.md",
     "zidane-github-claims-to-issues/references/groups.md"),
]


class ZidaneCopiesTest(unittest.TestCase):
    def test_copies_match_their_originals(self) -> None:
        for original, copy in COPIES:
            with self.subTest(copy=copy):
                self.assertEqual((ZIDANE / copy).read_bytes(), (GITHUB / original).read_bytes(),
                                 f"{copy} differs from github-workflows' {original}; copy it again")

    def test_every_zidane_script_is_a_listed_copy(self) -> None:
        listed = {copy for _, copy in COPIES}
        for path in ZIDANE.glob("*/scripts/*"):
            with self.subTest(path=path):
                self.assertIn(str(path.relative_to(ZIDANE)), listed)


if __name__ == "__main__":
    unittest.main()
