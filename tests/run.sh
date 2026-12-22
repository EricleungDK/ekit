#!/bin/bash
# Run all tests/*.test.sh; exit 1 if any fail.
# py.test.sh takes most of the time on every CPU; the other files run one at a time beside it, and its lines print last.
cd "$(dirname "$0")" || exit 1
rc=0
py="$(mktemp)"
bash py.test.sh >"$py" 2>&1 &
pid=$!
for f in *.test.sh; do
  [[ $f == py.test.sh ]] && continue
  echo "$f"
  bash "$f" || rc=1
done
echo "py.test.sh"
wait "$pid" || rc=1
cat "$py"; rm -f "$py"
case "$(uname -s)" in  # Windows: ekit in the real shells there (tests/windows-smoke.py)
  MINGW*|MSYS*) echo "windows-smoke.py"; "$(command -v python3 || command -v python)" windows-smoke.py || rc=1 ;;
esac
[[ $rc == 0 ]] && echo "ALL PASS" || echo "FAILURES"
exit $rc
