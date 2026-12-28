"""An adapter file with a value of the wrong type (#274) is refused by the field's name: exit 2, never a traceback.
ekit's own adapter files, broken one value at a time, are the cases; what tomllib reads from them is what is broken."""
import glob
import os
import tempfile
import unittest

import _kit
from scripts.mech_review import tomlfile
from scripts.mech_review.adapter_file import AdapterFileError, loads, parse

FILES = [os.path.join(_kit.ROOT, "scripts", "mech_review", "adapters", "ts.toml"),
         *sorted(glob.glob(os.path.join(_kit.ROOT, "tests", "fixtures", "adapters", "*.toml")))]
MINIRUN = os.path.join(_kit.ROOT, "tests", "fixtures", "adapters", "minirun.toml")
WRONG = (1, -1, 1.5, True, "", "x", [], [1], ["x"], [[]], [{}], {}, {"x": 1})  # one of each type, empty and not
LEFT_OUT = object()

_TOOLS = _kit.fixture_tools()  # #107: the fixtures' test-only tool `mut`, else minirun.toml is refused for it alone


def setUpModule():
    _TOOLS.start()


def tearDownModule():
    _TOOLS.stop()


def read(path):
    with open(path, "rb") as f:
        return f.read()


def with_runner(value):
    """minirun.toml with a [mutation.tool.runners] table, its `run.runner` this TOML value"""
    text = read(MINIRUN).decode("utf-8")
    return text.replace("\n[run]\n", f"\n[run]\nrunner = {value}\n") + "\n[mutation.tool.runners.fast]\n"


class RunnerThatIsNoList(unittest.TestCase):
    def test_the_command_line_ends_with_exit_2_and_names_run_runner(self):
        for value in ("1", "1.5", "true", '"fast"', '{ name = "fast" }'):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "bad.toml")
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(with_runner(value))
                r = _kit.run_cli(["r2", "--repo", tmp, "--base", "a", "--head", "b", "--stack", "minirun",
                                  "--test-paths", "tests/**", "--adapter", path])
                self.assertEqual((r.returncode, r.stdout), (2, ""))
                self.assertTrue(r.stderr.endswith(
                    f"adapter file {path}: run.runner: want an array of tables ([[run.runner]])\n"), r.stderr)

    def test_the_same_file_with_a_list_loads(self):
        adapter = loads(with_runner('[{ name = "fast" }]').encode("utf-8"), "good.toml")
        self.assertEqual(adapter.mutation_tool["runners"], {"fast": {}})


def broken(node, where=""):
    """(place and wrong value, a copy of node with it) for each value at any depth of node, each wrong type in its
    place and the key or the entry left out; node itself is not changed"""
    for key in list(node) if isinstance(node, dict) else range(len(node)) if isinstance(node, list) else ():
        place = f"{where}[{key}]" if isinstance(node, list) else f"{where}.{key}".lstrip(".")
        for bad in WRONG:
            yield f"{place} = {bad!r}", replaced(node, key, bad)
        yield f"{place} left out", replaced(node, key, LEFT_OUT)
        for name, value in broken(node[key], place):
            yield name, replaced(node, key, value)


def replaced(node, key, value):
    new = node.copy()
    if value is LEFT_OUT:
        del new[key]
    else:
        new[key] = value
    return new


class EveryValueOfTheWrongType(unittest.TestCase):
    def test_no_wrong_type_in_ekits_own_adapter_files_ends_in_a_raw_error(self):
        for path in FILES:
            with self.subTest(file=os.path.basename(path)):
                data = tomlfile.loads(read(path), path, AdapterFileError, "an adapter file")
                parse(data)  # the file as it is loads: each refusal below is the break's own
                raw, refused = [], 0
                for name, bad in broken(data):
                    try:
                        parse(bad)
                    except AdapterFileError:
                        refused += 1
                    except Exception as e:  # what the command line would print as a traceback
                        raw.append(f"{name}: {type(e).__name__}: {e}")
                self.assertEqual(raw, [])
                self.assertGreater(refused, 0)


if __name__ == "__main__":
    unittest.main()
