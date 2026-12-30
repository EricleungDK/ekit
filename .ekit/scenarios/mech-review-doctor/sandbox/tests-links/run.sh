#!/bin/bash
source "$EKIT_REPO/.ekit/scenarios/lib.sh"
source "$EKIT_PARENT_DIR/fixtures/sandbox.sh"

# a fresh repo whose tests/ holds one tracked link: link_repo <name> <link path under tests/> <target>; sets R.
# Its pytest stays out of a link to a dir above: it would run the one test again on each turn of that loop, until the
# system refuses the path (after 40 links on Linux), and on a busy machine that can end its collection in an error
# (seen in #330)
n=0
link_repo() { n=$((n + 1)); R="$PWD/r$n-$1"; py_repo "$R"; mkdir -p "$(dirname "$R/tests/$2")"; ln -s "$3" "$R/tests/$2"
  [[ "$3" != ..* ]] || printf 'norecursedirs = [".*", "%s"]\n' "${2##*/}" >> "$R/pyproject.toml"
  commit "$R" base
  [[ "$(git -C "$R" ls-files -s "tests/$2" | cut -c1-6)" == 120000 ]] || fail "$1: tests/$2 is not a tracked link"
  plain_ok "$R" "$1"
  eq "$1 tests in the checkout" "$(grep -oE '^[0-9]+ passed' "$(save_as "plain-$1.out")")" "1 passed"; }

# 2. links mutmut's copy cannot follow: prompt, named, no hang. Prompt is CPU time, not wall time: a busy machine
# (a second full scenario run beside this one) stretches the wall clock, never the work doctor does (#141). A hang
# that burns no CPU (a lock, a sleep) is still caught: doc fails on mr's exit 124 at the MR_LIMIT wall bound (90 s)
bad_link() { link_repo "$1" "$2" "$3"
  doc "$1" "$R"; sandbox_fail "$1"
  local cpu; cpu=$(<"$PWD/mr.cpu")
  (( cpu < 30 )) || fail "$1: doctor used ${cpu}s of CPU, want a prompt answer"
  has "$1 copy fails" "$PROBLEM" "sandbox cannot be built"
  has "$1 names the link" "$PROBLEM" "\`tests/$2\`"; }
bad_link up up ..
bad_link nested sub/root ../..
bad_link dangling gone nowhere/data.txt

# 3. links to existing paths outside the repo are fine
link_repo hosts hosts /etc/hosts; doc hosts "$R"; sandbox_ok hosts
mkdir -p "$PWD/elsewhere"; echo data > "$PWD/elsewhere/data.txt"
link_repo outside-dir ext "$PWD/elsewhere"; doc outside-dir "$R"; sandbox_ok outside-dir
echo "doctor tests-links ok"
