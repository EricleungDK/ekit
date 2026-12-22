"""The program deny lists (#27, #107) and the host's OS, shared by the rules that run an adapter file's programs: the
mutation tool's (adapter_file, mutation_tool, r0_runtime) and the parser's (adapter_file at load, parser_provenance at
run). A leaf module: it imports nothing of the engine. A deny list names programs, so it misses the ones nobody named:
it is the second check, behind the mutation tool's allowlist and the parser's install record (docs/adr/0002)."""
import re
import sys

WINDOWS_HOST = sys.platform.startswith(("win", "cygwin"))  # the OS the engine runs on: the one seam the tests set

SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "fish", "pwsh", "powershell", "cmd", "ash", "mksh", "yash")
# programs that run code they are given (a script, stdin, an option): never the parser, which is a program the package
# installs. With SHELLS; any case, `.exe` or not
INTERPRETERS = re.compile(r"(?:python|pypy|perl|php|lua|luajit|ruby|jruby|node|tclsh|wish)[0-9.]*|nodejs|deno|bun|irb|"
                          r"rscript|r|java|jshell|kotlin|scala|groovy|osascript|env|busybox|[gmn]?awk|sed|xargs|nohup|"
                          r"timeout|nice|time|sudo|doas|su|exec|"
                          # REPLs, script runners and package managers: each evaluates what it is given
                          r"ipython|ptpython|bpython|ts-node|tsx|py|npx|pnpx|bunx|yarn|pnpm|npm|uvx|pipx|pdm|poetry|"
                          r"hatch|rye|cargo|go|gem|bundle|rake|mix|elixir|iex|erl|escript|julia|swift|dotnet|mono|ghci|"
                          r"runghc|clojure|clj|sbcl|guile|racket|node-repl|"
                          # the shells, versioned too (`bash-5.2`, review N2)
                          r"(?:" + "|".join(SHELLS) + r")(?:-?[0-9][0-9.]*)?")
# programs that run the program they are given (#107): process and namespace wrappers, tracers and debuggers, makes
# (a recipe is a shell line) and the dynamic loaders (`ld-linux-x86-64.so.2 /bin/sh` runs sh). Any case, `.exe` or not.
# A deny list names programs, so it misses the ones nobody named: it is the second check, behind an allowlist (ADR 0002)
LAUNCHERS = re.compile(r"setsid|stdbuf|unshare|chroot|flock|strace|script|watch|"
                       # makes (#107 review F7, N2: gmake, bmake, nmake, pmake, dmake, remake, mingw32-make, make-4.3)
                       r"(?:[gbnpd]|re|mingw32-)?make(?:-[0-9][0-9.]*)?|"
                       r"ionice|chrt|taskset|numactl|nsenter|setpriv|runuser|fakeroot|proot|ltrace|gdb|lldb|valgrind|"
                       r"systemd-run|systemd-nspawn|eatmydata|faketime|catchsegv|parallel|find|ssh|docker|podman|bwrap|"
                       r"firejail|prlimit|xvfb-run|perf|rr|tini|rlwrap|torsocks|ccache|"
                       # the dynamic loaders, glibc's own `ld-2.31.so` (before 2.34) among them
                       r"ld(?:[0-9]*|-linux(?:-[a-z0-9_-]+)?|-musl-[a-z0-9_-]+|-[0-9][0-9.]*)\.so(?:\.[0-9]+)*")


def launcher(word):
    """True when a program word (a bare name or a path, any case, `.exe` `.cmd` `.bat` `.com` or not) is one of
    INTERPRETERS (#27's list, the shells in it) or LAUNCHERS (#107): a program that runs the code or the program it is
    given, never a tool's program."""
    n = name(word, True)
    return bool(INTERPRETERS.fullmatch(n) or LAUNCHERS.fullmatch(n))


def name(word, windows):
    """a program word's name as the rules compare it: its last path part, lower case, without `.exe` `.cmd` `.bat`
    `.com` (windows) or as it is. Every caller says which: there is no default."""
    last = re.split(r"[\\/]", word)[-1].lower()
    return re.sub(r"\.(?:exe|cmd|bat|com)$", "", last) if windows else last
