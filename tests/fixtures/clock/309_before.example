# tests/py/test_scenarios.py at 7c8900d~1, the lines that matter
class TestRun(unittest.TestCase):
    def test_a_timeout_stops_a_child_in_its_own_session_and_its_grandchild_for_every_format(self):
        """#59 (taste): a child that starts its own session is outside the scenario's process group, yet still its
        descendant: the timeout stops it and what it started"""
        tmp = os.path.realpath(self.tmp.name)
        helper = os.path.join(tmp, "own_session.py")
        late = "import sys, time; time.sleep(4); open(sys.argv[1], 'w').close()"
        write(tmp, "own_session.py",
              "import subprocess, sys, time\n"
              f"late = {late!r}\n"
              "child = ('import subprocess, sys, time; '\n"
              "         'p = subprocess.Popen([sys.executable, \"-c\", sys.argv[1], sys.argv[2] + \".grand\"]); '\n"
              "         'open(sys.argv[2] + \".grand.pid\", \"w\").write(str(p.pid)); '\n"
              "         'time.sleep(4); open(sys.argv[2], \"w\").close()')\n"
              "p = subprocess.Popen([sys.executable, '-c', child, late, sys.argv[1]], start_new_session=True)\n"
              "open(sys.argv[1] + '.pid', 'w').write(str(p.pid))\n"
              "time.sleep(30)\n")  # its parent lives on: the own-session child is a descendant when the timeout comes
