"""forgejo-workflows ships copies of parts of github-workflows; they must not drift."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / "plugins" / "github-workflows"
FORGEJO = ROOT / "plugins" / "forgejo-workflows"

# The issue-implementer sections that hold the forge-neutral standing rules.
SHARED_FIRST = "## Where you work"
SHARED_END = "## Your report"

HOOK = "hooks/preserve-coordinator-state.sh"
# The only lines the forgejo hook may change: its header comment and its state directory.
HOOK_CHANGES = {
    "# The github-epic-to-merged-prs and github-issue-burndown skills keep their state in":
        "# The forgejo-epic-to-merged-prs skill keeps its state in",
    '# "$(git rev-parse --git-common-dir)/coordinator/<name>.md". Claude Code appends this':
        '# "$(git rev-parse --git-common-dir)/coordinator/forgejo/<name>.md". Claude Code appends this',
    "    dir=$common/coordinator":
        "    # A subdirectory, so github-workflows' copy of this hook (which reads coordinator/*.md)\n"
        "    # and this one never print the same file twice when both plugins are installed.\n"
        "    dir=$common/coordinator/forgejo",
}


def shared_rules(path: Path) -> str:
    """The text from SHARED_FIRST up to SHARED_END in an issue-implementer definition."""
    text = path.read_text()
    return text[text.index(SHARED_FIRST):text.index(SHARED_END)]


class ForgejoCopiesTest(unittest.TestCase):
    def test_implementer_standing_rules_match(self) -> None:
        forgejo = FORGEJO / "agents/forgejo-issue-implementer.md"
        github = GITHUB / "agents/issue-implementer.md"
        self.assertEqual(shared_rules(forgejo), shared_rules(github),
                         f"the shared sections of {forgejo.name} differ from github-workflows' "
                         f"{github.name}; change both copies together")

    def test_hook_differs_only_in_its_state_directory(self) -> None:
        expected = "\n".join(HOOK_CHANGES.get(line, line)
                             for line in (GITHUB / HOOK).read_text().split("\n"))
        self.assertEqual((FORGEJO / HOOK).read_text(), expected,
                         f"forgejo-workflows' {HOOK} differs from github-workflows' beyond "
                         "its state directory; copy it again")

    def test_hooks_json_matches(self) -> None:
        self.assertEqual((FORGEJO / "hooks/hooks.json").read_bytes(),
                         (GITHUB / "hooks/hooks.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
