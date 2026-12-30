# tests/py/test_mutmut_limit.py at cb8fc107~1, the lines that matter
class Ended(unittest.TestCase):
    def ended(self, proc):
        """by mutmut's signal; a process that was not sent it is not"""
        try:
            return proc.wait(timeout=0.3) == -signal.SIGXCPU
        except subprocess.TimeoutExpired:
            return False
