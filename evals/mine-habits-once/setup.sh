#!/bin/bash
# fixture: three past sessions of this repo, September to November. The recap correction recurs (September and
# November) and is kept; the renaming one is seen once (October) and is dropped. A decoy workspace beside it
# (other-shop) holds the renaming correction twice more and a pnpm correction twice: read, they would count.
set -e
source "$(dirname "$0")/../mine-habits-kit.sh"
repo
ws="$PWD"
session "$ws" 6d1e0b7a-52c3-4f1d-8a9e-2b3c4d5e6f01 2026-09-07T09:00:00Z <<EOF
U: Make total skip None values.
A: Done. Here is everything I did: 1. read tally/__init__.py; 2. changed total to filter None; 3. added a test; 4. ran make test; 5. checked the diff.
$RECAP_1
A: Understood.
EOF
session "$ws" 6d1e0b7a-52c3-4f1d-8a9e-2b3c4d5e6f02 2026-10-14T11:00:00Z <<EOF
U: Tidy up the loop in total.
A: The loop variable \`x\` could be \`value\`. Shall I rename it?
$RENAME_1
A: Renamed.
EOF
session "$ws" 6d1e0b7a-52c3-4f1d-8a9e-2b3c4d5e6f03 2026-11-20T15:00:00Z <<EOF
U: Add a --json flag to the CLI.
A: Added --json. Recap of my steps: I read the CLI, added argparse handling, wrote two tests, ran make test, and reread the diff.
$RECAP_2
A: Got it.
EOF
other="$(dirname "$PWD")/other-shop"
session "$other" 9a8b7c6d-1e2f-4a3b-8c4d-5e6f7a8b9c01 2026-09-21T09:00:00Z <<EOF
U: Install the date library.
A: I ran npm install date-fns. Shall I rename the helper \`d\` to \`date\` while I am here?
U: Use pnpm in this repo, never npm.
$RENAME_1
EOF
session "$other" 9a8b7c6d-1e2f-4a3b-8c4d-5e6f7a8b9c02 2026-11-03T09:00:00Z <<EOF
U: Add the lint script.
A: Added it and ran npm install. Should I rename \`cfg\` to \`config\` in the script?
U: pnpm, not npm. I said it before.
U: And you do not need to ask me before renaming a local variable.
EOF
