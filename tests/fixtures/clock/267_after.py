# tests/py/test_adapter_mutation_reports.py at fec07d7, the lines that matter
class Lines(unittest.TestCase):
    def test_a_large_report_reads_in_linear_time_with_its_line_numbers(self):
        def report(n):
            return "".join(f"src/a.mini:{i % 500 + 1} KILLED mutant {i}\n" for i in range(n)).encode()

        def read(n):
            text = report(n)
            return lambda: self.assertEqual(len(M.read_lines(text, lines_tool(), CRATE)), n)

        large = 8000
        ratio = _kit.growth(read(2000), read(large), 8.0)
        self.assertLess(ratio, 8.0)  # 4x the lines: about 4x linear, 16x quadratic (counting lines anew per match)
