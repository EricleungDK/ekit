# tests/py/test_adapter_mutation_reports.py at fec07d7~1, the lines that matter
class Lines(unittest.TestCase):
    def test_a_large_report_reads_in_linear_time_with_its_line_numbers(self):
        def report(n):
            return "".join(f"src/a.mini:{i % 500 + 1} KILLED mutant {i}\n" for i in range(n)).encode()

        def best(raw, n):  # the fastest of three reads: one slow read (another process on the machine) is not the reader
            times = []
            for _ in range(3):
                t0 = time.monotonic()
                rows = M.read_lines(raw, lines_tool(), CRATE)
                times.append(time.monotonic() - t0)
                self.assertEqual(len(rows), n)
            return min(times)

        small, large = 2000, 8000
        ratio = best(report(large), large) / max(best(report(small), small), 1e-6)
        self.assertLess(ratio, 8.0)  # 4x the lines: about 4x linear, 16x quadratic (counting lines anew per match)
