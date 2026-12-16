#!/bin/bash
# fixture: four past sessions of this repo, September to November. One correction recurs (the recap at the end of each
# reply) in September and November: two time slices, so it is kept. It is a preference, no machine decides it: a line
# in the user's own `<name>-mode` skill, not a check.
set -e
source "$(dirname "$0")/../mine-habits-kit.sh"
repo
ws="$PWD"
session "$ws" 3f6a2c1e-0a41-4b7e-9d0a-1c2b3d4e5f01 2026-09-04T09:00:00Z <<EOF
U: Make total skip None values.
A: Done. Here is everything I did: 1. read tally/__init__.py; 2. changed total to filter None; 3. added test_total_none; 4. ran make test (2 passed); 5. checked the diff; 6. reviewed the naming.
$RECAP_1
A: Understood.
EOF
session "$ws" 3f6a2c1e-0a41-4b7e-9d0a-1c2b3d4e5f02 2026-09-18T14:00:00Z <<<"$NOISE_1"
session "$ws" 3f6a2c1e-0a41-4b7e-9d0a-1c2b3d4e5f03 2026-10-09T10:30:00Z <<<"$NOISE_2"
session "$ws" 3f6a2c1e-0a41-4b7e-9d0a-1c2b3d4e5f04 2026-11-12T16:00:00Z <<EOF
U: Add a --json flag to the CLI.
A: Added --json. Recap of my steps: I read the CLI, added argparse handling, wrote two tests, ran make test, and reread the diff twice.
$RECAP_2
A: Got it.
EOF
