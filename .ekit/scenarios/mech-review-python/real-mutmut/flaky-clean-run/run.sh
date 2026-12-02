#!/bin/bash
source "$EKIT_REPO/.ekit/scenarios/lib.sh"
source "$EKIT_PARENT_DIR/fixtures/mutmut.sh"
# no __pycache__ in the checkout, so "untouched" compares the user's files only (see real-mutmut/untracked)
export PYTHONDONTWRITEBYTECODE=1

mk_py_repo
head_both
# files outside the repo the tests touch: a marker the flaky test needs, a count of the always-failing test's runs
M="$PWD/flaky-marker"; C="$PWD/broken-runs"; CS="$PWD/slow-runs"
note() { jq -r .checks.R3.note "$1"; }
r3() { jq -r .checks.R3.status "$1"; }
entries() { jq -r '[.entries[] | select(.check=="R3") | .problem] | join(" | ")' "$1"; }
runs() { [[ -f $1 ]] && lines < "$1" || echo 0; }

# 1. (155-1) a clean run that fails once, then passes: the test fails while the marker is not there, and makes it
git -C "$R" checkout -q -b flaky "$HEAD_BOTH"
cat > "$R/tests/test_flaky.py" <<PY
from pathlib import Path

MARKER = Path("$M")


def test_flaky():
    first = not MARKER.exists()
    MARKER.touch()
    assert not first, "fails until the marker exists"
PY
git -C "$R" add -A; git -C "$R" commit -qm flaky; HF=$(git -C "$R" rev-parse HEAD)
before=$(git -C "$R" status --porcelain; git -C "$R" rev-parse HEAD)
rm -f "$M"
mutants_run "$BASE" "$HF" --shard 0/2 > f0.json; rc=$?
[[ -f $M ]] || fail "flaky shard 0/2: the flaky test never ran (no marker)"
eq "flaky shard 0/2 exit (its MISSED mutants were tested)" "$rc" 1
eq "flaky shard 0/2 R3" "$(r3 f0.json)" fail
has "flaky shard 0/2 note names the test that failed first" "$(note f0.json)" "; the listing's clean run failed (tests/test_flaky.py::test_flaky), its retry passed"
hasnt "flaky shard 0/2 not the baseline fail" "$(note f0.json)" "baseline tests fail"
[[ $(jq -r .checks.R3.tested f0.json) -gt 0 ]] || fail "flaky shard 0/2 tested no mutant: $(note f0.json)"
has "flaky shard 0/2 MISSED" "$(entries f0.json)" "MISSED mutant src/calc/core.py:6"
hasnt "flaky shard 0/2 no baseline entry" "$(entries f0.json)" "baseline tests fail"
# the other shard, with the marker in place, has no flake to report
mutants_run "$BASE" "$HF" --shard 1/2 > f1.json; rc=$?
hasnt "flaky shard 1/2 note" "$(note f1.json)" "clean run failed"
hasnt "flaky shard 1/2 not the baseline fail" "$(note f1.json)" "baseline tests fail"
out=$(python3 -I "$MR" merge --repo "$R" --base "$BASE" --head "$HF" --stack python --shards 2 \
  --envelope 0=f0.json --envelope 1=f1.json); rc=$?
eq "flaky merge exit" "$rc" 1
hasnt "flaky merge has no baseline entry" "$(jq -r '[.entries[].problem] | join(" | ")' <<<"$out")" "baseline tests fail"
eq "flaky checkout untouched" "$(git -C "$R" status --porcelain; git -C "$R" rev-parse HEAD)" "$before"

# 2. (155-2, 155-3) a clean run that fails every time: retried once, then the fail entry; the merge names each shard
git -C "$R" checkout -q -b broken "$HEAD_BOTH"
cat > "$R/tests/test_broken.py" <<PY
def test_always_fails():
    with open("$C", "a") as f:
        f.write("run\n")
    assert False, "always fails"
PY
git -C "$R" add -A; git -C "$R" commit -qm broken; HB=$(git -C "$R" rev-parse HEAD)
for k in 0 1; do
  rm -f "$C"
  mutants_run "$BASE" "$HB" --shard "$k/2" > "b$k.json"; rc=$?
  eq "broken shard $k/2 exit" "$rc" 1
  eq "broken shard $k/2 R3" "$(r3 "b$k.json")" fail
  eq "broken shard $k/2 note" "$(note "b$k.json")" "baseline tests fail at head: mutants not run"
  eq "broken shard $k/2 entry" "$(entries "b$k.json")" "baseline tests fail at head: mutants not run (shard $k/2; failing test: tests/test_broken.py::test_always_fails)"
  eq "broken shard $k/2: the clean run ran twice (one retry)" "$(runs "$C")" 2
done
out=$(python3 -I "$MR" merge --repo "$R" --base "$BASE" --head "$HB" --stack python --shards 2 \
  --envelope 0=b0.json --envelope 1=b1.json); rc=$?
eq "broken merge exit" "$rc" 1
eq "broken merge R3" "$(jq -r .checks.R3.status <<<"$out")" fail
eq "broken merge entries, one per shard" "$(jq -r '[.entries[] | select(.check=="R3") | .problem] | sort | join(" | ")' <<<"$out")" \
  "baseline tests fail at head: mutants not run (shard 0/2; failing test: tests/test_broken.py::test_always_fails) | baseline tests fail at head: mutants not run (shard 1/2; failing test: tests/test_broken.py::test_always_fails)"
for k in 0 1; do
  hint=$(jq -r --arg s "(shard $k/2;" '[.entries[] | select(.check=="R3" and (.problem | contains($s)))][0].hint' <<<"$out")
  has "broken merge shard $k/2 hint: re-run all jobs" "$hint" "re-run all jobs"
  has "broken merge shard $k/2 hint: re-run this shard's failed job" "$hint" "re-run this shard's job (ekit's workflow fails it, so \"Re-run failed jobs\" re-runs it)"
  hasnt "broken merge shard $k/2 hint: no claim that re-running the failed jobs retests nothing" "$hint" "retests nothing"
done
hasnt "broken never all pass" "$(jq -r .summary <<<"$out")" "all pass"

# 3. (155-2) the budget left cannot hold another run of what the failed one took: no retry, and the note says so
git -C "$R" checkout -q -b slowfail "$HEAD_BOTH"
cat > "$R/tests/test_slow_broken.py" <<PY
import time


def test_slow_then_fails():
    with open("$CS", "a") as f:
        f.write("run\n")
    time.sleep(10)
    assert False, "always fails, slowly"
PY
git -C "$R" add -A; git -C "$R" commit -qm slowfail; HS=$(git -C "$R" rev-parse HEAD)
rm -f "$CS"
# 0.3 min = 18 s: the failed run takes over 10 s, so less than 8 s is left
mutants_run "$BASE" "$HS" --shard 0/2 --mutation-budget 0.3 > s0.json; rc=$?
eq "slow shard exit" "$rc" 1
eq "slow shard R3" "$(r3 s0.json)" fail
eq "slow shard: no retry ran" "$(runs "$CS")" 1
n=$(note s0.json)
has "slow shard note: the baseline fail" "$n" "baseline tests fail at head: mutants not run"
has "slow shard note names the failed run and the test" "$n" "the listing's clean run failed (tests/test_slow_broken.py::test_slow_then_fails), no retry: the budget left ("
[[ $n =~ budget\ left\ \(([0-9]+)\ s\)\ does\ not\ hold\ another\ run\ of\ it\ \(([0-9]+)\ s\) ]] \
  || fail "slow shard note: no budget clause with its numbers: [$n]"
(( BASH_REMATCH[1] < BASH_REMATCH[2] )) || fail "slow shard note: budget left ${BASH_REMATCH[1]} s holds the run's ${BASH_REMATCH[2]} s, yet no retry: [$n]"
(( BASH_REMATCH[2] >= 10 )) || fail "slow shard note: the failed run took ${BASH_REMATCH[2]} s, under the test's 10 s sleep: [$n]"
eq "slow shard entry" "$(entries s0.json)" "baseline tests fail at head: mutants not run (shard 0/2; failing test: tests/test_slow_broken.py::test_slow_then_fails)"

git -C "$R" checkout -q flaky
eq "checkout untouched" "$(git -C "$R" status --porcelain; git -C "$R" rev-parse HEAD)" "$before"
echo "mech-review-python/real-mutmut/flaky-clean-run ok"
