# tests/py/test_mutmut_limit.py at cb8fc107, the lines that matter
class Ended(unittest.TestCase):
    def ended(self, proc):
        """by mutmut's signal. It is waited for only when it was sent, and then for as long as the machine needs"""
        return (proc.pid, signal.SIGXCPU) in self.sent and proc.wait() == -signal.SIGXCPU
