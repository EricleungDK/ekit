# tests/py/test_scenarios.py at c08493f, the lines that matter
class TestRun(unittest.TestCase):
    def test_a_timeout_stops_a_child_in_its_own_session_and_its_grandchild_for_every_format(self):
        """#59 (taste): a child that starts its own session is outside the scenario's process group, yet still its
        descendant: the timeout stops it and what it started. What the stop missed leaves a file, and only once the stop
        is over (a .go file says so): a slow stop fails nothing"""
        tmp = os.path.realpath(self.tmp.name)
        helper = os.path.join(tmp, "own_session.py")
        late = ("import os, sys, time\n"  # its last two arguments: the file it waits for, the file it leaves
                "end = time.time() + 30\n"  # a killed test run leaves no process for good
                "while time.time() < end and not os.path.exists(sys.argv[-2]): time.sleep(0.05)\n"
                "open(sys.argv[-1], 'w').close()")
        write(tmp, "own_session.py",
              "import subprocess, sys, time\n"
              f"late = {late!r}\n"
              "child = ('import subprocess, sys; late, go, mark = sys.argv[1:]; '\n"
              "         'p = subprocess.Popen([sys.executable, \"-c\", late, go, mark + \".grand\"]); '\n"
              "         'open(mark + \".grand.pid\", \"w\").write(str(p.pid)); exec(late)')\n"
              "mark = sys.argv[1]\n"
              "p = subprocess.Popen([sys.executable, '-c', child, late, mark + '.go', mark], start_new_session=True)\n"
              "open(mark + '.pid', 'w').write(str(p.pid))\n"
              "time.sleep(30)\n")  # its parent lives on: the own-session child is a descendant when the timeout comes
