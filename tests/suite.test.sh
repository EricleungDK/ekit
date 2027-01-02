#!/bin/bash
# What `bash tests/run.sh` says about tests/py, on a small tree of its own. A shell suite, not a tests/py module: run.sh
# reads this file's result itself, so a py.test.sh that loses results cannot hide it.
source "$(dirname "$0")/lib.sh"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/tests/py"
cp "$ROOT/tests/run.sh" "$ROOT/tests/lib.sh" "$ROOT/tests/py.test.sh" "$ROOT/tests/py_module.py" "$T/tests/"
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

mod d_fails <<'EOF'
    def test_one(self):
        self.fail("seeded")
EOF
suite
eq "$rc" "1" "a module after it fails → exit 1"
has "$out" "FAILURES" "a module after it fails → FAILURES"
has "$out" "test_d_fails.py (exit 1):" "the failing module is named"
has "$out" "AssertionError: seeded" "the failing module's output is printed"
rm "$T/tests/py/test_d_fails.py"

# hooks-macos (1) stood still in py.test.sh for hours on 2 Jan 2027, its log naming no module: a module that outlives
# PY_MODULE_CAP fails with its name and its processes, and none of them is left running
mod e_stands_still <<'EOF'
    def test_one(self):
        import subprocess
        subprocess.run([sys.executable, "-c", "import time; time.sleep(600)  # e_stands_still"], start_new_session=True)
EOF
start=$SECONDS
out="$(PY_MODULE_CAP=3 bash "$T/tests/py.test.sh" 2>&1)"; rc=$?
eq "$rc" "1" "a module past its cap → exit 1"
(( SECONDS - start < 60 )) && ok "a module past its cap ends the run within a minute" || fail "the run waited $((SECONDS - start)) s"
has "$out" "test_e_stands_still.py (exit timeout):" "the module past its cap is named"
has "$out" "still running after 3 s; its processes:" "its processes are listed"
has "$out" "time.sleep(600)  # e_stands_still" "the listing shows the child that holds it"
pgrep -f "# e_stands_still" >/dev/null && fail "a process of the module is left running" || ok "no process of the module left"
done_tests
