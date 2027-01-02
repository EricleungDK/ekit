"""Run one tests/py module for py.test.sh, with a time limit: `python3 tests/py_module.py ROOT MODULE RESULTS CAP`.

Writes RESULTS/MODULE.out (what unittest printed), .time ("real user sys" seconds) and .rc (its exit code). A module
still running after CAP seconds is stopped with every process it started, and its .rc is `timeout`: a module that
stands still fails the job with its name, not after GitHub's six hours with none (hooks-macos, 2 Jan 2027). Before it is
stopped, .out gets each of its processes, and what each one is doing where this machine can say (py-spy, else
macOS's sample)."""
import os
import resource
import shutil
import signal
import subprocess
import sys
import time


def tree(root):
    """root and the processes under it, as `ps` lines"""
    ps = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,stat=,etime=,command="], capture_output=True, text=True)
    rows = [line.split(None, 4) for line in ps.stdout.splitlines()]
    kids, keep = {}, []
    for row in rows:
        if len(row) >= 4:
            kids.setdefault(row[1], []).append(row)
    todo = [row for row in rows if row and row[0] == str(root)]
    while todo:
        row = todo.pop()
        keep.append(row)
        todo += kids.get(row[0], [])
    return keep


def stacks(pid):
    """what pid is doing, or "" where no tool here can say"""
    spy = shutil.which("py-spy")
    if spy:
        cmd = [spy, "dump", "--pid", pid]
        if os.geteuid() and sys.platform == "darwin":
            cmd = ["sudo", "-n"] + cmd
    elif shutil.which("sample"):
        cmd = ["sample", pid, "1"]
    else:
        return ""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return f"{cmd[0]}: no answer in 60 s\n"
    return r.stdout[-6000:] + r.stderr[-2000:]


def main(root, module, res, cap):
    base = os.path.join(res, module)
    start = time.monotonic()
    with open(base + ".out", "w") as out:
        proc = subprocess.Popen([sys.executable, "-m", "unittest", "discover", "-s", "tests/py", "-p", module],
                                cwd=root, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = proc.wait(timeout=cap)
        except subprocess.TimeoutExpired:
            rc = "timeout"
            out.write(f"\n---- py_module: still running after {cap:.0f} s; its processes:\n")
            rows = tree(proc.pid)
            out.write("".join(" ".join(row) + "\n" for row in rows))
            for row in rows:
                out.write(f"---- py_module: process {row[0]}:\n{stacks(row[0])}")
            out.flush()
            for row in rows:  # a process may have a session of its own
                try:
                    os.kill(int(row[0]), signal.SIGKILL)
                except (OSError, ValueError):
                    pass
            proc.wait()
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    with open(base + ".time", "w") as f:
        f.write(f"{time.monotonic() - start:.2f} {used.ru_utime:.2f} {used.ru_stime:.2f}\n")
    with open(base + ".rc", "w") as f:
        f.write(f"{rc}\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]))
