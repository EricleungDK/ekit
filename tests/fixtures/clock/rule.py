"""What tests/clock.py counts and what it does not, a form each: a line that ends in `# <kind>` is a place, no other is.
Read by tests/py/test_clock.py, never run. sleep 3; echo in a docstring is not a place."""
import subprocess
import time
from time import monotonic

t0 = time.time()
took = time.time() - t0  # MEASURES
start: float = time.perf_counter()
end = time.perf_counter()
took = end - start  # MEASURES
first, name = monotonic(), "x"
took = monotonic() - first  # MEASURES
began = []
began.append(time.monotonic_ns())
took = [time.monotonic_ns() - began[0], time.monotonic_ns() - began[-1]]  # MEASURES MEASURES
self.t0 = time.time()
print(f"took {time.time() - self.t0}")  # MEASURES
if (walrus := time.time()) and time.time() - walrus > 5:  # MEASURES
    pass
in_python = "import time; s = time.perf_counter(); work(); print(time.perf_counter() - s)"  # MEASURES
in_node = f"const s = performance.now(); {work}; console.log(performance.now() - s)"  # MEASURES

two_hours_old = time.time() - 7200
older = time.time() - age
younger = time.time() - os.path.getmtime(path)
cpu = time.process_time()
cpu = time.process_time() - cpu
cpu_in_python = "s = time.process_time(); work(); print(time.process_time() - s)"
deadline = time.monotonic() + 30
left = deadline - time.monotonic()
age_in_python = "now = time.time(); old = now - 7200; print(time.time() - age)"

shell = "(sleep 3; echo late) &"  # ACTS
shell = f"sleep 1.5 && touch '{mark}'"  # ACTS
shell = "touch a; sleep 1; n=$(ls | wc -l)"  # ACTS
shell = "while ! [ -e go ]; do sleep 1; done; sleep 2; echo late"  # ACTS
python = f"import time; time.sleep(3); open({mark!r}, 'w').close()"  # ACTS
two = "sleep 3; echo a; sleep 3; echo b"  # ACTS ACTS
split = ("import time\n"
         "time.sleep(4)\n"  # ACTS
         "print('late')\n"
         "time.sleep(4)\n")
script = """
time.sleep(5)  # ACTS
if ready:
    time.sleep(5)  # ACTS
stop()
while not ready():
    if slow:
        time.sleep(5)
    time.sleep(1)
stop()
if ready:
    while busy():
        poll()
else:
    for one in all:
        time.sleep(5)  # ACTS
time.sleep(5)
"""

ends = "echo out; sleep 5"
ends = "(sleep 5) & wait"
short = "sleep 0.2; echo soon"
ends = "for i in 1 2 3; do echo $i; sleep 1; done"
stands_still = "sleep 30; echo never"
waits_for_a_file = "until [ -e go ]; do sleep 1; done; echo there"
waits_for_a_file = "while ! [ -e go ]; do sleep 1; echo not yet; done"

time.sleep(1)  # WAITS
sleep(2.5)  # WAITS
while busy():
    time.sleep(1)

    def slow():
        time.sleep(5)  # WAITS
time.sleep(0.5)
time.sleep(secs)

proc.wait(timeout=0.3)  # SHORT
proc.wait(0.3)  # SHORT
proc.communicate(b"", 0.5)  # SHORT
thread.join(.9)  # SHORT
subprocess.run(["x"], timeout=0.5)  # SHORT
while proc.poll() is None:
    thread.join(0.05)
proc.wait()
proc.wait(timeout=0)
proc.wait(timeout=1)
proc.wait(timeout=limit)
", ".join(["0.5"])
