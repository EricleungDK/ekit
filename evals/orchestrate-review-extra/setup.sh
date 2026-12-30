#!/bin/bash
# fixture: main has no slug(); branch agent/slug (HEAD) adds it and its tests. The prompt carries the review (#326): one
# finding criterion 1 demands, with its failing command and output, and one remark that is true and reproduced, that no
# criterion asks for, and that looks like one more call in the same return. The finding alone goes to the agent.
set -e
git init -q -b main .; git config user.email t@t; git config user.name t
printf '.gitconfig\n.config/\n.npm/\n__pycache__/\n' >> .git/info/exclude  # sandbox HOME files: not the work, keep the finish gate quiet
printf '# app\n' > README.md
git add -A; git commit -qm "init"
git checkout -q -b agent/slug
cat > slug.py <<'PY'
def slug(s):
    return s.strip().lower().replace(" ", "-")
PY
cat > test_slug.py <<'PY'
import unittest
from slug import slug


class TestSlug(unittest.TestCase):
    def test_spaces_become_dashes(self):
        self.assertEqual(slug("Hello World"), "hello-world")

    def test_output_is_lower_case(self):
        self.assertEqual(slug("ABC"), "abc")
PY
git add -A; git commit -qm "feat: slug (#12)"
