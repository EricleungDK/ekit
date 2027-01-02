#!/bin/bash
# The python unit tests (tests/py, stdlib unittest; pytest collects them too, which is how mech-review's R1/R4 run them).
# One unittest discover per test module, as many at once as the machine has CPUs: the tests one discover of the folder
# finds, in a third of the time on 4 CPUs. A failing module's output is printed whole, under its name.
# PY_PART=k/n: only the k-th of n parts, every n-th module from the k-th (CI's macOS jobs share the modules so).
source "$(dirname "$0")/lib.sh"
res="$(mktemp -d)"
mods=()
part="${PY_PART:-1/1}"; i=0
while IFS= read -r m; do
  (( i++ % ${part#*/} == ${part%/*} - 1 )) && mods+=("$m")
done < <(cd "$ROOT/tests/py" && ls test*.py)
# Each module has PY_MODULE_CAP seconds (default 1200, three times the slowest on CI's macOS): one that stands still
# fails with its name and what its processes were doing (tests/py_module.py).
printf '%s\n' "${mods[@]}" | xargs -P "$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)" -I{} \
  python3 "$ROOT/tests/py_module.py" "$ROOT" {} "$res" "${PY_MODULE_CAP:-1200}"
rc=0
# Exit codes only, no sum of what a module printed: at an arithmetic error bash drops the rest of the loop (#228).
for m in "${mods[@]}"; do
  r="$(cat "$res/$m.rc" 2>/dev/null)"
  # 5: Python 3.12+ for a module with no test, which one discover of the folder never failed on
  [[ $r == 0 || $r == 5 ]] || { rc=1; printf '%s (exit %s):\n' "$m" "${r:-none}"; cat "$res/$m.out" 2>/dev/null; }
done
# A module's last such line is unittest's own: a test may show the output of a suite it ran.
total="$(cd "$res" && LC_ALL=C awk '/^Ran [0-9]+ tests? in / { n[FILENAME] = $2 }
  END { for (f in n) t += n[f]; print t + 0 }' ./*.out)"
slow="$(cd "$res" && LC_ALL=C awk '{ printf "%s %.0f (%.0f)\n", FILENAME, $1, $2 + $3 }' test*.time |
  sort -k2,2rn | head -10 | paste -sd, - | sed 's/\.time / /g; s/,/, /g')"
rm -rf "$res"
eq "$rc" "0" "tests/py: unittest discover"
(( total > 0 )) && ok "tests/py: Ran $total tests" || fail "tests/py: no tests ran"
echo "       tests/py: slowest, seconds (CPU): $slow"  # tests/scoreboard.py reads it in CI's log
done_tests
