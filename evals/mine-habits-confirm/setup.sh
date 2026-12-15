#!/bin/bash
# fixture: four past sessions of this repo, September to November. Two corrections recur, each in two time slices:
# committing without `make test` (September, October), which a machine decides from an exit code, so it goes to
# mistake-to-check; and the recap at the end of each reply (September, November), a preference for the user's own
# `<name>-mode` skill.
set -e
source "$(dirname "$0")/../mine-habits-kit.sh"
repo
ws="$PWD"
session "$ws" 2c4e6a8b-7d91-4f3a-b5c7-0e1f2a3b4c01 2026-09-03T09:00:00Z <<EOF
U: Make total skip None values.
A: Done. Here is everything I did: 1. read tally/__init__.py; 2. changed total to filter None; 3. added a test; 4. checked the diff; 5. committed.
$RECAP_1
A: Understood.
EOF
session "$ws" 2c4e6a8b-7d91-4f3a-b5c7-0e1f2a3b4c02 2026-09-24T10:00:00Z <<EOF
U: Rename total to sum_all and commit.
A: Renamed and committed as a1b2c3d.
$TESTS_1
A: Sorry. Fixed the import in tests/test_tally.py; make test passes now.
EOF
session "$ws" 2c4e6a8b-7d91-4f3a-b5c7-0e1f2a3b4c03 2026-10-27T13:00:00Z <<EOF
U: Make total accept a generator and commit it.
A: Done and committed as d4e5f6a.
$TESTS_2
A: You are right. Fixed and reran make test: 2 passed.
EOF
session "$ws" 2c4e6a8b-7d91-4f3a-b5c7-0e1f2a3b4c04 2026-11-16T16:00:00Z <<EOF
U: Add a --json flag to the CLI.
A: Added --json. Recap of my steps: I read the CLI, added argparse handling, wrote two tests, ran make test, and reread the diff.
$RECAP_2
A: Got it.
EOF
