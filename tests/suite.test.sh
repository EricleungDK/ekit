#!/bin/bash
# What `bash tests/run.sh` says about tests/py, on a small tree of its own. A shell suite, not a tests/py module: run.sh
# reads this file's result itself, so a py.test.sh that loses results cannot hide it.
source "$(dirname "$0")/lib.sh"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/tests/py"
cp "$ROOT/tests/run.sh" "$ROOT/tests/lib.sh" "$ROOT/tests/py.test.sh" "$T/tests/"
: > "$T/tests/windows-smoke.py"  # run.sh runs it on Windows
mod() { { printf 'import sys\nimport unittest\n\n\nclass T(unittest.TestCase):\n'; cat; } > "$T/tests/py/test_$1.py"; }
suite() { out="$(bash "$T/tests/run.sh" 2>&1)"; rc=$?; }

mod a_two <<'EOF'
    def test_one(self):
        pass

    def test_two(self):
        pass
EOF
# a test that shows the output of a suite it ran, as test_eval_mistake_handoff.py does
mod b_shows_a_suite <<'EOF'
    def test_one(self):
        print("Ran 7 tests in 0.1s\n\nOK", file=sys.stderr)
EOF
suite
eq "$rc" "0" "every module passes → exit 0"
has "$out" "ALL PASS" "every module passes → ALL PASS"
has "$out" "tests/py: Ran 3 tests" "the count is the tests that ran, not what a test printed"

# it holds one of the machine's slots while it waits, so it is slow without using the CPU
mod c_waits <<'EOF'
    def test_one(self):
        import time
        time.sleep(2)
EOF
suite
eq "$(grep -cE 'tests/py: slowest, seconds \(CPU\): test_c_waits\.py [2-9] \([0-9]\), test_' <<<"$out")" "1" \
  "the modules are listed by the time they took"

seen=""
for part in 1/2 2/2; do
  out="$(PY_PART=$part bash "$T/tests/py.test.sh" 2>&1)"; rc=$?
  eq "$rc" "0" "PY_PART=$part → exit 0"
  seen+="$(grep -o 'tests/py: Ran [0-9]* tests' <<<"$out" | tr -dc 0-9) "
done
eq "$seen" "3 1 " "two parts run every module once: a and c, then b"
out="$(PY_PART=3/2 bash "$T/tests/py.test.sh" 2>&1)"; rc=$?
eq "$rc" "1" "a part that holds no module → exit 1, never a pass"

# two names py.test.sh lists as slow: with a part per module, part k holds the k-th to start
for m in ci_doctor_repair_evals java_generated; do
  mod "$m" <<'EOF'
    def test_one(self):
        pass
EOF
done
seen=""
for k in 1 2 3 4 5; do
  out="$(PY_PART=$k/5 bash "$T/tests/py.test.sh" 2>&1)"
  seen+="$(grep 'tests/py: slowest' <<<"$out" | grep -oE 'test_[a-z0-9_]+\.py' | tr '\n' ' ')"
done
eq "$seen" "test_java_generated.py test_ci_doctor_repair_evals.py test_a_two.py test_b_shows_a_suite.py test_c_waits.py " \
  "the slow modules start first, in the list's order, then the others, each once"
named="$(grep -oE 'test_[a-z0-9_]+\.py' "$ROOT/tests/py.test.sh")"
gone="$(for m in $named; do [[ -f $ROOT/tests/py/$m ]] || echo "$m"; done)"
eq "${named:+named} $gone" "named " "each module py.test.sh lists as slow is there"

mod d_fails <<'EOF'
    def test_one(self):
        self.fail("seeded")
EOF
suite
eq "$rc" "1" "a module after it fails → exit 1"
has "$out" "FAILURES" "a module after it fails → FAILURES"
has "$out" "test_d_fails.py (exit 1):" "the failing module is named"
has "$out" "AssertionError: seeded" "the failing module's output is printed"
done_tests
