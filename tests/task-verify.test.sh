source "$(dirname "$0")/lib.sh"
# The verify workflow as any agent or person drives it: real processes, no session id, the branch holds the commands.
TV="$ROOT/scripts/task-verify.py"
T="$(cd "$(mktemp -d)" && pwd -P)"; trap 'rm -rf "$T"' EXIT  # physical path: macOS temp dirs sit behind a symlink
export EKIT_STATE="$T/state"
unset CLAUDE_CODE_SESSION_ID

R="$T/repo"; mkdir -p "$R/sub"; git -C "$R" init -q -b main; echo a > "$R/a.txt"; git -C "$R" add -A
git -C "$R" -c user.email=t@t -c user.name=t commit -q -m init

for e in TaskCreated TaskCompleted; do
  eq "$(jq -c ".hooks.$e" "$ROOT/hooks/hooks.json")" "null" "hooks.json: no $e hook (declaring is explicit)"
done
has "$(jq -c '.hooks.Stop' "$ROOT/hooks/hooks.json")" 'finish-gate.py' "hooks.json: the Stop hook stays"

out="$(python3 -I "$TV" --repo "$R" check)"; eq "$?" "4" "nothing declared → check exits 4"
has "$out" "no verify command was declared for branch \`main\`" "check names the branch"

out="$(python3 -I "$TV" --repo "$R" declare -- test -f a.txt 2>&1)"; eq "$?" "0" "declare without a session id"
has "$out" "is a verify command of branch \`main\`" "declare names the branch"
out="$(python3 -I "$TV" --repo "$R" finish)"; eq "$?" "1" "declared, not run → finish refuses"
has "$out" "no run recorded" "finish says what is missing"

(cd "$R/sub" && python3 -I "$TV" run -- test -f a.txt 2>/dev/null); eq "$?" "0" "run from a subdir: repo root is the cwd"
out="$(python3 -I "$TV" --repo "$R" finish)"; eq "$?" "0" "passing run → finish allows done"
has "$out" "passed on these files" "finish names the backing run"
ls "$EKIT_STATE"/verify/*/verify.json >/dev/null 2>&1 && ok "record under EKIT_STATE" || fail "record under EKIT_STATE"
eq "$(git -C "$R" status --porcelain)" "" "run leaves the worktree clean"

echo b >> "$R/a.txt"
out="$(python3 -I "$TV" --repo "$R" check)"; eq "$?" "1" "edit after the pass → not green"
has "$out" "changed since" "check names the stale pass"

python3 -I "$TV" --repo "$R" run -- 'echo out; exit 4' >"$T/o" 2>"$T/e"; eq "$?" "4" "run exits with the command's code"
has "$(cat "$T/o")" "out" "run passes the command's output through"

out="$(jq -nc --arg c "$R" '{cwd:$c,last_assistant_message:"## Finish: done"}' | python3 -I "$TV" finish --hook)"
eq "$(jq -r .decision <<<"$out")" "block" "stop hook: a done report on unverified files → block"
out="$(jq -nc --arg c "$R" '{cwd:$c,last_assistant_message:"## Finish: done",stop_hook_active:true}' | python3 -I "$TV" finish --hook)"
eq "$out" "" "stop hook: the stop right after a block passes"

python3 -I "$TV" --repo "$R" install-pre-push 2>/dev/null; eq "$?" "0" "install-pre-push"
[ -x "$R/.git/hooks/pre-push" ] && ok "pre-push hook is executable" || fail "pre-push hook is executable"
git init -q --bare "$T/remote.git"; git -C "$R" remote add origin "$T/remote.git"
git -C "$R" push -q origin main 2>"$T/e"; eq "$?" "1" "push with a red check → refused"
has "$(cat "$T/e")" "[ekit] pre-push: not pushed" "push refusal says why"
python3 -I "$TV" --repo "$R" run -- test -f a.txt 2>/dev/null
git -C "$R" push -q origin main 2>/dev/null; eq "$?" "0" "push once the check is green"

python3 -I "$TV" run 2>/dev/null; eq "$?" "2" "run without a command → usage error"

# whose run counts (#298): `good` holds ok.txt, so the command passes there and fails in every other checkout
C="test -f ok.txt"
tv() { python3 -I "$TV" --repo "$T/$1" "${@:2}" 2>/dev/null; }
for w in good bad new; do git -C "$R" worktree add -q -b $w "$T/$w"; echo $w > "$T/$w/$w.txt"; tv $w declare -- $C; done
echo ok > "$T/good/ok.txt"; tv bad run -- $C; tv good run -- $C
out="$(tv good finish)"; eq "$?:$out" "0:\`$C\`: passed on these files" "a linked worktree whose own run passed → done"
out="$(tv bad finish)"; eq "$?" "1" "a linked worktree whose run failed, another one passed → not done"
has "$out" "\`$C\`: the run exited 1" "it says that the run failed"
out="$(tv new finish)"; eq "$?" "1" "a linked worktree that never ran it, another one passed → not done"
has "$out" "\`$C\`: no run recorded" "it says that there is no run"
tv repo declare -- $C
out="$(python3 -I "$ROOT/scripts/ekit.py" report --repo "$R" 2>/dev/null)"; eq "$?" "0" "the main checkout: a unit passed and is unchanged → done"
has "$out" "\`$C\`: passed in the worktree $T/good, unchanged since" "the report names the unit's worktree"
tv repo run -- $C; out="$(tv repo finish)"; eq "$?" "1" "the main checkout: its own run failed → not done, whatever a unit recorded"
has "$out" "\`$C\`: the run exited 1" "it says that its own run failed"
done_tests
