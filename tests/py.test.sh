#!/bin/bash
# The python unit tests (tests/py, stdlib unittest; pytest collects them too, which is how mech-review's R1/R4 run them).
# One unittest discover per test module, as many at once as the machine has CPUs: the tests one discover of the folder
# finds, in a third of the time on 4 CPUs. A failing module's output is printed whole, under its name.
# PY_PART=k/n: only the k-th of n parts, every n-th module from the k-th (CI's macOS jobs share the modules so).
# The slowest modules start first: each part gets its share of them, and none is left to run alone at the end. They are
# macOS's slowest (the `slowest` line in its logs), the longer of each two second: part 1 there runs other files too.
source "$(dirname "$0")/lib.sh"
res="$(mktemp -d)"
mods=()
slow=(
  test_java_generated.py test_ci_doctor_repair_evals.py
  test_eval_taste_setup_guide.py test_ci_doctor_setup_evals.py
  test_issue108_parser.py test_r3_cap.py
  test_issue107_launchers.py test_parser_cli.py
)
part="${PY_PART:-1/1}"; i=0
while IFS= read -r m; do
  (( i++ % ${part#*/} == ${part%/*} - 1 )) && mods+=("$m")
done < <(cd "$ROOT/tests/py" && { for m in "${slow[@]}"; do [[ -f $m ]] && echo "$m"; done; ls test*.py; } |
  awk '!seen[$0]++')
printf '%s\n' "${mods[@]}" | xargs -P "$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)" -I{} bash -c \
  'cd "$1" && TIMEFORMAT="%R %U %S" &&
   { time python3 -m unittest discover -s tests/py -p "$2" >"$3/$2.out" 2>&1; } 2>"$3/$2.time"
   echo $? >"$3/$2.rc"' _ "$ROOT" {} "$res"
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
