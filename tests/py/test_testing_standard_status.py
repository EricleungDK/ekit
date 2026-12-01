"""The testing standard's status is a list, one item per line (#135): every behaviour change edits the status (the
co-change rule `behaviour-status-line`), so two open PRs that each add or edit a different item must merge with no
conflict. Items are separated by a blank line, so edits of neighbouring items never touch; `.gitattributes` merges
the doc with `union`, so two items added at the same place (the end of the list) are both kept (git drops the blank
line the two sides share, so those two end up next to each other). The merges run on a
fixture repo holding this checkout's doc and `.gitattributes`; the co-change case runs R2 through `cli.main`."""
import json
import os
import re
import subprocess
import tempfile
import unittest

import _kit
from test_adapter_cli import Repo

DOC = "docs/testing-standard.md"
RULE_FILE = ".ekit/co-change.toml"


def read(rel):
    with open(os.path.join(_kit.ROOT, rel), encoding="utf-8") as f:
        return f.read()


def status(text):
    """(index of the first item line, index of the last, the items) of the doc's status list: the lines starting `- `
    after the line starting `Status` and before the next `## ` heading. Each item is one line, at most one blank line
    between two; anything else in the list fails the test."""
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Status"))
    end = next(i for i in range(start, len(lines)) if lines[i].startswith("## "))
    idx = [i for i in range(start, end) if lines[i].startswith("- ")]
    if not idx:
        raise AssertionError("the status has no list items")
    for a, b in zip(idx, idx[1:]):  # a blank line between two items; none after a union merge of two added items
        if b - a > 2 or any(lines[a + 1:b]):
            raise AssertionError(f"items {lines[a][:40]!r} and {lines[b][:40]!r} are not one line each")
    return idx[0], idx[-1], [lines[i][2:] for i in idx]


def key(item):
    """an item's name: its text before the first `(` or `:` (`R3 cap`, `Python stack`)."""
    return re.split(r"[(:]", item, maxsplit=1)[0].strip()


def add_item(text, item):
    """the doc with `item` added at the end of the status list, as a PR adds its item."""
    lines = text.split("\n")
    last = status(text)[1]
    return "\n".join(lines[:last + 1] + ["", "- " + item] + lines[last + 1:])


def edit_item(text, n, words):
    """the doc with `words` appended to the status list's item n (0-based)."""
    lines = text.split("\n")
    first = status(text)[0]
    lines[[i for i in range(first, len(lines)) if lines[i].startswith("- ")][n]] += " " + words
    return "\n".join(lines)


class StatusList(unittest.TestCase):
    def test_the_status_is_a_list_of_one_line_items_each_with_its_own_name(self):
        _, _, items = status(read(DOC))
        self.assertGreaterEqual(len(items), 30)
        names = [key(i) for i in items]
        self.assertEqual([n for n in names if names.count(n) > 1], [])  # a union merge of one item edited twice
        self.assertTrue(all(n for n in names), names)


class Merge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(tmp.name)
        self.doc = read(DOC)
        self.repo.commit({DOC: self.doc, ".gitattributes": read(".gitattributes")}, "base")

    def merge_branches(self, doc_a, doc_b):
        """commits doc_a on branch a and doc_b on branch b, both from main, and merges a into b: the merged doc."""
        for name, doc in (("a", doc_a), ("b", doc_b)):
            self.repo.git("checkout", "-q", "-b", name, "main")
            self.repo.commit({DOC: doc}, name)
        r = subprocess.run(["git", "-C", self.repo.path, "-c", "user.email=t@t", "-c", "user.name=t",
                            "-c", "commit.gpgsign=false", "merge", "--no-edit", "a"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.repo.path, DOC), encoding="utf-8") as f:
            return f.read()

    def test_two_branches_that_each_add_a_different_item_merge_with_no_conflict(self):
        merged = self.merge_branches(add_item(self.doc, "Feature A (#901): what A does."),
                                     add_item(self.doc, "Feature B (#902): what B does."))
        items = status(merged)[2]
        self.assertEqual(items, status(self.doc)[2] + ["Feature B (#902): what B does.",
                                                        "Feature A (#901): what A does."])

    def test_two_branches_that_edit_neighbouring_items_merge_with_no_conflict_and_no_copy(self):
        merged = self.merge_branches(edit_item(self.doc, 0, "Edited by A."), edit_item(self.doc, 1, "Edited by B."))
        before, after = status(self.doc)[2], status(merged)[2]
        self.assertEqual(after, [before[0] + " Edited by A.", before[1] + " Edited by B."] + before[2:])


class CoChange(unittest.TestCase):
    """the rule still reads the doc as a whole: a behaviour change that adds its status item has no entry, one that
    leaves the status alone has the rule's entry."""

    def run_r2(self, head_files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Repo(tmp.name)
        base = repo.commit({"scripts/mech_review/r2.py": "X = 1\n", "CHANGELOG.md": "# c\n",
                            "docs/mech-review-ci.md": "# d\n", DOC: read(DOC), RULE_FILE: read(RULE_FILE)}, "base")
        head = repo.commit({"scripts/mech_review/r2.py": "X = 2\n", "CHANGELOG.md": "# c\n- x\n",
                            "docs/mech-review-ci.md": "# d\n- x\n", **head_files}, "head")
        r = _kit.run_cli(["r2", "--repo", repo.path, "--base", base, "--head", head, "--stack", "python",
                          "--test-paths", "tests/**"])
        self.assertEqual(r.returncode, 0, r.stderr)
        return [e["problem"].split("`")[1] for e in json.loads(r.stdout)["entries"]]

    def test_a_behaviour_change_that_adds_its_status_item_gives_no_entry(self):
        self.assertEqual(self.run_r2({DOC: add_item(read(DOC), "Feature A (#901): what A does.")}), [])

    def test_a_behaviour_change_that_leaves_the_status_alone_gives_the_status_entry(self):
        self.assertEqual(self.run_r2({}), ["behaviour-status-line"])


if __name__ == "__main__":
    unittest.main()
