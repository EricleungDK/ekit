#!/bin/bash
# The suites run on any host with bash, git and python3 (#46): no tool stock macOS or Git for Windows lacks.
source "$(dirname "$0")/lib.sh"

# sha1: stdin to hex digest, as sha1sum's first field (FIPS 180 test vectors)
eq "$(printf abc | sha1)" "a9993e364706816aba3e25717850c26c9cd0d89d" "sha1: abc"
eq "$(printf '' | sha1)" "da39a3ee5e6b4b0d3255bfef95601890afd80709" "sha1: empty input"
eq "$(printf 'R2tests/a.rsb' | sha1 | cut -c1-8)" "$(python3 -c 'import hashlib; print(hashlib.sha1(b"R2tests/a.rsb").hexdigest()[:8])')" "sha1: bytes as given, no newline added"

# STOP_AFTER: a suite another test runs ends at the last line that test reads, and never as a pass (#397)
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
cat > "$T/inner.sh" <<EOF
source "$ROOT/tests/lib.sh"
mkdir "$T/tmp"; trap 'rm -rf "$T/tmp"' EXIT
echo "FAIL a bad one (not by fail)"
eq 1 1 "first"
echo "left to what it starts: \$(bash -c 'echo "[\$STOP_AFTER]"')"
[[ \$BAD == early ]] && fail "early"
eq 1 1 "second half"
eq 1 \$BAD_EQ "a bad one"
echo "ran to the end"
done_tests
EOF
inner() { env "$@" bash "$T/inner.sh" 2>&1; echo "exit $?"; }
WHOLE=$'FAIL a bad one (not by fail)\n  ok   first\nleft to what it starts: []'
eq "$(inner BAD_EQ=1)" "$WHOLE"$'\n  ok   second half\n  ok   a bad one\nran to the end\nexit 0' "STOP_AFTER unset: to the end"
eq "$(inner BAD_EQ=1 STOP_AFTER=)" "$(inner BAD_EQ=1)" "STOP_AFTER empty: to the end"
eq "$(inner BAD_EQ=1 STOP_AFTER='ok   no such line')" "$(inner BAD_EQ=1)" "STOP_AFTER never printed: to the end, as without it"
eq "$(inner BAD_EQ=1 STOP_AFTER='ok   second')" "$WHOLE"$'\n  ok   second half\nexit 3' "STOP_AFTER: nothing after that line, and no pass"
eq "$(inner BAD_EQ=1 STOP_AFTER='ok   second' BAD=early)" "$WHOLE"$'\n  FAIL early\n  ok   second half\nexit 1' \
  "STOP_AFTER: exit 1 with a FAIL before it"
eq "$(inner BAD_EQ=2 STOP_AFTER='FAIL a bad')" "$WHOLE"$'\n  ok   second half\n  FAIL a bad one\nexit 1' \
  "STOP_AFTER: a FAIL line ends it too, no line of another program does"
eq "$(inner BAD_EQ=1 STOP_AFTER='FAIL a bad')" "$(inner BAD_EQ=1)" "STOP_AFTER: an ok line is not the FAIL line asked for"
eq "$(inner BAD_EQ=1 STOP_AFTER='ok   first' >/dev/null; ls "$T")" "inner.sh" "STOP_AFTER: the suite's own clean-up runs"

# no suite calls sha1sum or timeout: absent on stock macOS
cmd_at() { cd "$ROOT/tests" && grep -nE "(^|[|;&(]|\\\$\\() *$1" lib.sh *.test.sh | grep -v '^helpers.test.sh:'; }
eq "$(cmd_at 'sha1sum')" "" "no suite runs sha1sum"
eq "$(cmd_at 'timeout +[0-9]')" "" "no suite runs timeout"

# LF checkouts whatever core.autocrlf says
eq "$(git -C "$ROOT" check-attr text eol -- tests/lib.sh | tr '\n' ' ')" "tests/lib.sh: text: auto tests/lib.sh: eol: lf " ".gitattributes: text=auto eol=lf"

# every PR adds a CHANGELOG line under `## Unreleased`: a local merge keeps both sides, no conflict
eq "$(git -C "$ROOT" check-attr merge -- CHANGELOG.md)" "CHANGELOG.md: merge: union" ".gitattributes: CHANGELOG.md merge=union"
done_tests
