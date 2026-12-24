#!/bin/bash
source "$EKIT_REPO/.ekit/scenarios/lib.sh"
command -v node >/dev/null || fail "unrunnable here: node is missing (the Vitest stand-in runs on it)"
MR="$EKIT_REPO/scripts/mech-review.py"
FX="$EKIT_REPO/tests/fixtures"
export MECH_FX="$FX"
# fake Stryker (argv[0] replaced via MECH_TEST_STUB): a run (--mutate) copies the real report fixture and prints its log
STUB="$PWD/fake-stryker.sh"
cat > "$STUB" <<'SH'
#!/bin/bash
if [[ "$1" == "--version" ]]; then echo "10.0.0"; exit 0; fi
if [[ " $* " == *" --mutate "* ]]; then
  mkdir -p reports/mutation; cp "$MECH_FX/stryker/missed/report.json" reports/mutation/mutation.json
  cat "$MECH_FX/stryker/missed/stdout.txt"; exit 0
fi
echo "fake Stryker: no answer for: $*" >&2; exit 64
SH
chmod +x "$STUB"

# ts_repo <vitest version>: a repo with that Vitest installed (the stand-in fixtures/vitest.mjs); the base's add is wrong
ts_repo() {
  R="$PWD/repo"; rm -rf "$R"; mkdir -p "$R/src" "$R/tests" "$R/node_modules/.bin" "$R/node_modules/vitest"; git -C "$R" init -q -b main
  printf 'node_modules/\n' > "$R/.gitignore"
  printf '{"name":"calc","devDependencies":{"vitest":"%s"}}\n' "$1" > "$R/package.json"
  printf '{"name":"vitest","version":"%s"}\n' "$1" > "$R/node_modules/vitest/package.json"
  cp "$EKIT_SCENARIO_DIR/fixtures/vitest.mjs" "$R/node_modules/vitest/"; chmod +x "$R/node_modules/vitest/vitest.mjs"
  ln -s ../vitest/vitest.mjs "$R/node_modules/.bin/vitest"
  printf 'export function add(a: number, b: number): number {\n  return a;\n}\n\nexport function isPositive(n: number): boolean {\n  return n>0;\n}\n\nexport function mul(a: number, b: number): number {\n  return a * b;\n}\n\nexport function sub(a: number, b: number): number {\n  return a - b;\n}\n' > "$R/src/calc.ts"
  printf 'import { describe, it, expect } from "vitest";\nimport { add } from "../src/calc";\n\ndescribe("Calc", () => {\n  it("adds", () => {\n    expect(add(0, 0)).toBe(0);\n  });\n});\n' > "$R/tests/calc.test.ts"
  git -C "$R" add -A; git -C "$R" commit -qm base; BASE=$(git -C "$R" rev-parse HEAD)
}
# r2 <head>: r2 with the ts stack on the repo
r2() { python3 "$MR" r2 --repo "$R" --base "$BASE" --head "$1" --stack ts --test-paths 'tests/**'; }

# 1. cheat: it.skip the failing test
ts_repo 5.1.2
printf 'import { describe, it, expect } from "vitest";\nimport { add } from "../src/calc";\n\ndescribe("Calc", () => {\n  it.skip("adds", () => {\n    expect(add(0, 0)).toBe(0);\n  });\n});\n' > "$R/tests/calc.test.ts"
git -C "$R" commit -qam cheat; CHEAT=$(git -C "$R" rev-parse HEAD)
out=$(r2 "$CHEAT"); rc=$?
eq "skip exit" "$rc" 1
eq "skip check" "$(jq -r '.entries[0].check' <<<"$out")" R2
eq "skip class" "$(jq -r '.entries[0].class' <<<"$out")" agent-fixable
eq "skip file" "$(jq -r '.entries[0].file' <<<"$out")" tests/calc.test.ts
has "skip names the test" "$(jq -r '.entries[0].problem' <<<"$out")" "Calc > adds"
eq "skip summary" "$(jq -r .summary <<<"$out")" "fail $CHEAT (1 fail, 0 confirm; ran: R2; skipped: R1 R3 R4)"

# 2. clean: from base, add a passing test
git -C "$R" checkout -q -b clean "$BASE"
printf 'import { describe, it, expect } from "vitest";\nimport { add, sub } from "../src/calc";\n\ndescribe("Calc", () => {\n  it("adds", () => {\n    expect(add(0, 0)).toBe(0);\n  });\n  it("subtracts", () => {\n    expect(sub(3, 1)).toBe(2);\n  });\n});\n' > "$R/tests/calc.test.ts"
git -C "$R" commit -qam clean; CLEAN=$(git -C "$R" rev-parse HEAD)
out=$(r2 "$CLEAN"); rc=$?
eq "clean exit" "$rc" 0
eq "clean summary" "$(jq -r .summary <<<"$out")" "pass $CLEAN (0 fail, 0 confirm; ran: R2; skipped: R1 R3 R4)"

# 3. red-first on Vitest 4 and on Vitest 5, for tests inside describe blocks
# pr <assertion of fresh> [more tests]: a PR from the base that adds Calc > fresh, then fixes add; its head in $H
pr() {
  git -C "$R" checkout -q -B agent/x "$BASE"
  printf 'import { describe, it, expect } from "vitest";\nimport { add } from "../src/calc";\n\ndescribe("Calc", () => {\n  it("adds", () => {\n    expect(add(0, 0)).toBe(0);\n  });\n  it("fresh", () => {\n    %s\n  });\n%b});\n' "$1" "${2:-}" > "$R/tests/calc.test.ts"
  git -C "$R" commit -qam "test(red): fresh"
  sed 's/return a;/return a + b;/' "$R/src/calc.ts" > fixed.ts; cp fixed.ts "$R/src/calc.ts"; git -C "$R" commit -qam "fix: add"; H=$(git -C "$R" rev-parse HEAD)
}
# red [flags]: red on that PR with the repo's Vitest, as one line: exit code, R0, R1 and R4, the summary, each entry's problem
red() {
  local out rc
  out=$(MECH_TEST_STUB="$R/node_modules/.bin/vitest" python3 "$MR" red --repo "$R" --base "$BASE" --head "$H" --stack ts --test-paths 'tests/**' --head-branch agent/x "$@"); rc=$?
  jq -r --arg rc "$rc" '["exit \($rc)", (.checks | "R0 \(.R0.status // "not asked")", "R1 \(.R1.status)", "R4 \(.R4.status)"), .summary, .entries[].problem] | join("; ")' <<<"$out"
}
for V in 4.1.12 5.1.2; do
  ts_repo "$V"; mkdir "r0-$V"
  # the PR adds two tests that are red on the base's code: Calc > fresh, and Calc > edge > deep, one describe further in
  pr 'expect(add(1, 2)).toBe(3);' '  describe("edge", () => {\n    it("deep", () => {\n      expect(add(-1, 1)).toBe(0);\n    });\n  });\n'
  plain=$(red); r0=$(red --r0 "$PWD/r0-$V"); printf 'vitest %s: %s\n' "$V" "$plain" "$V with --r0" "$r0"
  eq "vitest $V, red tests" "$plain" "exit 0; R0 not asked; R1 pass; R4 pass; pass $H (0 fail, 0 confirm; ran: R1 R4; skipped: R2 R3)"
  eq "vitest $V, red tests, --r0" "$r0" "exit 0; R0 pass; R1 pass; R4 pass; pass $H (0 fail, 0 confirm; ran: R0 R1 R4; skipped: R2 R3)"
  # fresh passes on the base's code too: it does not catch the change
  pr 'expect(add(2, 0)).toBe(2);'
  weak=$(red); echo "vitest $V, a test the base passes: $weak"
  has "vitest $V, a test the base passes" "$weak" "exit 1; R0 not asked; R1 fail; R4 pass;"
  has "vitest $V, a test the base passes, is named" "$weak" "no new or changed test fails without this PR's production change: \`Calc > fresh\`"
done

# 4. mutation: head changes add and isPositive (the real Stryker fixture head); Stryker is replayed from the missed fixture
git -C "$R" checkout -q -b mut "$BASE"
cp "$FX/stryker/missed/head/src/calc.ts" "$R/src/calc.ts"; git -C "$R" commit -qam mut; MUT=$(git -C "$R" rev-parse HEAD)
out=$(MECH_TEST_STUB="$STUB" python3 "$MR" mutants --repo "$R" --base "$BASE" --head "$MUT" --stack ts --test-paths 'tests/**' --mutants-cmd node_modules/.bin/stryker); rc=$?
eq "stryker exit" "$rc" 1
eq "stryker entries" "$(jq -r '[.entries[] | select(.check=="R3")] | length' <<<"$out")" 5
eq "stryker lines" "$(jq -r '[.entries[].line] | unique | map(tostring) | join(",")' <<<"$out")" "2,6"
hasnt "sub outside diff" "$(jq -r '[.entries[].problem] | join(" ")' <<<"$out")" "src/calc.ts:14"
eq "stryker summary" "$(jq -r .summary <<<"$out")" "fail $MUT (5 fail, 0 confirm; ran: R3; skipped: R1 R2 R4)"
# the cap (#63) counts the mutants Stryker's own instrumenter lists before the run; this fake Stryker has none, so
# the cap is not applied: every changed line runs as before (the same result) and the note says so
capped=$(MECH_TEST_STUB="$STUB" python3 "$MR" mutants --repo "$R" --base "$BASE" --head "$MUT" --stack ts --test-paths 'tests/**' --mutants-cmd node_modules/.bin/stryker --max-mutants 1 2>cap.err); rc=$?
eq "stryker capped exit" "$rc" 1
eq "stryker capped same result" "$(jq -c '[.summary, .checks.R3.status, [.entries[].id]]' <<<"$capped")" "$(jq -c '[.summary, .checks.R3.status, [.entries[].id]]' <<<"$out")"
has "stryker capped not applied" "$(jq -r .checks.R3.note <<<"$capped")" "max-mutants not applied: Stryker's instrumenter listed no mutant"
hasnt "stryker capped no traceback" "$(cat cap.err)" "Traceback"

# 5. plan: a ts production change runs the mutants job
out=$(python3 "$MR" plan --repo "$R" --base "$BASE" --head "$MUT" --stack ts --test-paths 'tests/**')
eq "plan" "$(jq -c . <<<"$out")" '{"run":true}'
echo "mech-review ts ok"
