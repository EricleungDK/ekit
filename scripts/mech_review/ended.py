"""The wait for a program the engine started: until it ends, or its limit runs out (#379)."""
import os
import select
import time

ONE_POLL = 86400  # seconds: the OS takes its limit as an int of milliseconds, 24 days at most


def wait(proc, timeout):
    """proc.wait(timeout=timeout), over as soon as proc is: with a limit, Python's own looks, sleeps up to 50 ms and
    looks again. Linux says when a process ends (os.pidfd_open); any other OS, and one that refuses the call, gets
    Python's own wait."""
    if timeout is None or proc.returncode is not None:  # its code is known: its number may be another's by now
        return proc.wait()
    end = time.monotonic() + timeout
    try:
        fd = os.pidfd_open(proc.pid)
    except (AttributeError, OSError):
        return proc.wait(timeout=timeout)
    try:
        ends = select.poll()
        ends.register(fd, select.POLLIN)
        ends.poll(min(max(timeout, 0), ONE_POLL) * 1000)
    finally:
        os.close(fd)
    return proc.wait(timeout=end - time.monotonic())
