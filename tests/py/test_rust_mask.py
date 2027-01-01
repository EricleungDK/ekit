"""What stack.mask blanks of a Rust text: comments and the nested ones in them, strings, raw strings and char literals. A
lifetime, a label and the code stay, and so do the line ends and the length."""
import tracemalloc
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import stack


class Mask(unittest.TestCase):
    def same(self, *rows):
        """each row's text, masked, is its second part: a dot there stands for a blank"""
        for text, want in rows:
            with self.subTest(text=text):
                self.assertEqual(stack.mask(text), want.replace(".", " "))

    def test_a_line_comment_ends_before_its_line_end(self):
        self.same(("a//b\nc", "a...\nc"), ("//\"\n'a'", "...\n..."), ("a//b", "a..."), ("a/b", "a/b"), ("", ""), ("XxX", "XxX"))

    def test_a_block_comment_ends_with_the_ones_nested_in_it(self):
        self.same(("a/*b*/c", "a.....c"), ("/*a/*b*/c*/d", "...........d"), ("/*/*/**/*/*/a*/", "............a*/"),
                  ("/*a\n/*b*/", "...\n....."), ("/*/a*/b", "......b"), ("a*/b/**/c", "a*/b....c"), ("/**/*/", "....*/"),
                  ("/*/", "..."), ("/*", ".."), ("a/*b*", "a...."))

    def test_a_string_ends_past_its_quote_or_at_the_texts_end(self):
        self.same(('a"b"c', "a...c"), ('""a', "..a"), ('"a\nb"c', "..\n..c"), (r'"a\"b"c', "......c"), (r'"a\\"b', ".....b"),
                  ('"a\\\nb"c', "...\n..c"), ('a"b', "a.."), ('a"', "a."), ('"a\\', "..."), ('"//"a', "....a"),
                  ('"\'"a', "...a"))

    def test_a_raw_string_ends_at_its_own_mark_and_reads_no_escape(self):
        self.same((r'r"a\"b', ".....b"), ('r#"a"b"#c', "........c"), ('br##"a"#"##c', "...........c"), ('cr"a"b', ".....b"),
                  (' r"\\"a', ".....a"), ('r#"a', "...."), ("r#fn", "r#fn"), ("rbc", "rbc"))

    def test_the_end_of_a_word_starts_no_raw_string(self):
        self.same((r'br"\"a', ".....a"), (r'xr"\"a"b', "xr.....b"), (r'_r"\"a"b', "_r.....b"), (r'1r"\"a"b', "1r.....b"),
                  (r'(r"\"a', "(....a"))

    def test_a_char_literal_is_told_from_a_lifetime_by_its_closing_quote(self):
        self.same(("'a'b", "...b"), ("'''b", "...b"), ("'\"'b", "...b"), ("'\n'b", ".\n.b"), (r"'\''b", "....b"),
                  (r"'\\'b", "....b"), (r"'\u{1F}'b", "........b"), ("<'a, 'b>", "<'a, 'b>"), ("'ab'c'", "'ab..."),
                  ("'a: loop", "'a: loop"), ("'a", "'a"), ("'", "'"), ("'\\", ".."), ("'\\n", "..."), ("'\\nb", "...."))

    def test_a_long_literal_needs_no_memory_for_each_of_its_characters(self):
        # the list of the characters and the text joined again: 9 bytes each
        for name, body in (("plain", "a" * 200000), ("escapes", "\\n" * 100000)):
            with self.subTest(name):
                text = f'a"{body}"b'
                tracemalloc.start()
                self.addCleanup(tracemalloc.stop)
                self.assertEqual(stack.mask(text), "a" + " " * 200002 + "b")
                self.assertLess(tracemalloc.get_traced_memory()[1], 20 * len(text))
                tracemalloc.stop()


if __name__ == "__main__":
    unittest.main()
