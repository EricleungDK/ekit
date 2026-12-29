"""R1 and R4 run a new or changed Rust test under the name cargo knows it by, and report that test's own result (#297).
cargo puts the modules of a test's file before the name ekit reads in the file: `tests::is_one` in src/cart/mod.rs is
`cart::tests::is_one`. Asked for by another name, nothing runs, or another file's test does and answers for it.

Each module file of the project here, and src/lib.rs, has a test `tests::is_one`, so a wrong name gets another file's
result. Cargo stands in for `cargo test`, through cli.main in this process."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import red
from scripts.mech_review.stack import RustAdapter
from test_stack_plan import Repo


def rust_test(name, left="1", right="1"):
    return f"#[test]\nfn {name}() {{ assert_eq!({left}, {right}); }}\n"


def one(*sides):
    return "#[cfg(test)]\nmod tests {\n" + rust_test("is_one", *sides) + "}\n"


def toml(name, *more):
    return "\n".join([f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"', *more, ""])


APP = "crates/app/Cargo.toml"
PROJECT = {
    "Cargo.toml": toml("shop", '[[test]]\nname = "qa"\npath = "./qa/main.rs"  # not in tests/',
                       '[[example]]\nname = "show"\ntest = true\n[[bench]]\nname = "speed"\ntest = true',
                       '[workspace]\nmembers = ["crates/app"]'),
    "src/lib.rs": "pub fn price() -> i32 { 1 }\npub mod cart;\nmod deep { pub(crate) mod well; }\nmod r#type;\n" + one(),
    "src/cart/mod.rs": "mod tax;\n" + one(),
    "src/cart/tax.rs": one(),
    "src/deep/well.rs": one(),
    "src/type.rs": one(),
    "src/main.rs": "fn main() {}\nmod tests {\nmod inner {\n" + rust_test("in_main") + "}\n}\n",
    "src/bin/one.rs": "fn main() {}\n" + rust_test("in_one"),
    "src/bin/tool/main.rs": "mod args;\nfn main() {}\n" + rust_test("in_tool"),
    "src/bin/tool/args.rs": one(),
    "examples/show.rs": "fn main() {}\n" + rust_test("in_show"),
    "benches/speed.rs": rust_test("in_speed"),
    "tests/api/main.rs": "mod orders;\n" + rust_test("in_api"),
    "tests/api/orders.rs": one(),
    "tests/more.rs": "mod common;\n" + rust_test("in_more"),
    "tests/shop.rs": "mod common;\n" + rust_test("in_shop"),
    "tests/common/mod.rs": "mod util;\n" + one(),
    "tests/common/util.rs": one(),
    "qa/main.rs": "mod flow;\n" + rust_test("in_qa"),
    "qa/flow.rs": one(),
    APP: toml("app"),
    "crates/app/src/lib.rs": "mod cart;\n" + one(),  # the root package has tests of both these names
    "crates/app/src/cart.rs": one(),
}
# the tests of PROJECT as `cargo test -- --list` names them, one dict for each crate: {name: the file its code is in}
COMMON = {"common::tests::is_one": "tests/common/mod.rs", "common::util::tests::is_one": "tests/common/util.rs"}
LISTED = [
    {"tests::is_one": "src/lib.rs", "cart::tests::is_one": "src/cart/mod.rs",
     "cart::tax::tests::is_one": "src/cart/tax.rs", "deep::well::tests::is_one": "src/deep/well.rs",
     "r#type::tests::is_one": "src/type.rs"},
    {"tests::inner::in_main": "src/main.rs"},
    {"in_one": "src/bin/one.rs"},
    {"in_tool": "src/bin/tool/main.rs", "args::tests::is_one": "src/bin/tool/args.rs"},
    {"in_show": "examples/show.rs"},
    {"in_api": "tests/api/main.rs", "orders::tests::is_one": "tests/api/orders.rs"},
    {"in_more": "tests/more.rs", **COMMON},
    {"in_qa": "qa/main.rs", "flow::tests::is_one": "qa/flow.rs"},
    {"in_shop": "tests/shop.rs", **COMMON},
    {"in_speed": "benches/speed.rs"},
]
FILES = {file: name for tests in LISTED for name, file in tests.items()}
ROOTS = [file for file, name in FILES.items() if "in_" in name]
MODULES = [file for file in FILES if file not in ROOTS]  # and src/lib.rs
IN_APP = [{"tests::is_one": "crates/app/src/lib.rs", "cart::tests::is_one": "crates/app/src/cart.rs"}]


class Cargo:
    """`cargo test -- --exact NAME`: each crate runs its tests of that whole name, as libtest does, and cargo stops
    after the first crate with a failure. `cargo test` at a root that is a package leaves the members out; with the
    member's --manifest-path it runs those of the member alone."""

    def __init__(self, crates=LISTED, app=IN_APP):
        self.crates = {"cargo test": crates, f"cargo test --manifest-path {APP}": app}

    def __call__(self, argv, cwd):
        *command, dashes, exact, asked = argv
        assert (dashes, exact) == ("--", "--exact"), argv
        out = ""
        for tests in self.crates[" ".join(command)]:
            ran = {name: self.passes(cwd, file, name) for name, file in tests.items() if name == asked}
            out += f"running {len(ran)} tests\n"
            out += "".join(f"test {name} ... {'ok' if ok else 'FAILED'}\n" for name, ok in ran.items())
            failed = list(ran.values()).count(False)
            out += f"test result: {'FAILED' if failed else 'ok'}. {len(ran) - failed} passed; {failed} failed; 0 ignored\n"
            if failed:
                return 101, out
        return 0, out

    def passes(self, cwd, file, name):
        """whether the assert of this test in its own file holds; shop::price() is what src/lib.rs says there"""
        def found(pattern, file):
            with open(os.path.join(cwd, file)) as f:
                return re.search(pattern, f.read()).groups()
        left, right = found(rf"fn {name.split('::')[-1]}\(\) {{ assert_eq!\((.+), (.+)\); }}", file)
        return (found(r"fn price\(\) -> i32 { (\d) }", "src/lib.rs")[0] if left == "shop::price()" else left) == right


class Case(unittest.TestCase):
    def red(self, changed, base=PROJECT, cargo=Cargo(), project_dir="."):
        """what `mech-review.py red` says of a pull request that gives these files of base these texts"""
        repo = Repo(self)
        mb, head = repo.commit(base), repo.commit(changed)
        with mock.patch.object(red, "default_runner", lambda: cargo):
            r = _kit.run_cli(["red", "--repo", repo.path, "--base", mb, "--head", head, "--stack", "rust",
                              "--project-dir", project_dir, "--test-paths", "tests/**", "--head-branch", "claude/pr"])
        return json.loads(r.stdout)

    def r4(self, *args):
        """{file: what R4 says of its test} for the entries of such a pull request"""
        return {e["file"]: e["problem"].split("` ")[1] for e in self.red(*args)["entries"] if e["check"] == "R4"}


FAILED, NOT_RUN = "failed 5 of 5 runs at head (fail)", "did not run at head"


class OwnResult(Case):
    """a pull request changes the test in each of these files, every second one fails, and R4 names those alone"""

    def check(self, files):
        for failing in (files[::2], files[1::2]):
            with self.subTest(failing=failing):
                changed = {f: PROJECT[f].replace("(1, 1)", "(1, 2)" if f in failing else "(2, 2)") for f in files}
                self.assertEqual(self.r4(changed), dict.fromkeys(failing, FAILED))

    def test_a_test_in_a_module_file_gets_its_own_result(self):
        self.check(MODULES + ["crates/app/src/cart.rs"])

    def test_a_test_in_a_crate_root_gets_its_own_result(self):
        self.check(ROOTS)

    def test_a_test_in_a_member_s_crate_root_gets_its_own_result(self):
        """in_app passes, and tests::is_one fails, which passes in src/lib.rs"""
        changed = {"crates/app/src/lib.rs": "mod cart;\n" + rust_test("in_app", "2", "2") + one("1", "2")}
        app = [{"in_app": "crates/app/src/lib.rs", **IN_APP[0]}]
        for what, base, cargo in (
            ("a package in the project dir: `cargo test` there leaves the member out", PROJECT, Cargo(app=app)),
            ("a workspace alone: it runs every member, and the command has no --manifest-path",
             {**PROJECT, "Cargo.toml": '[workspace]\nmembers = ["crates/app"]\n'}, Cargo(app, [])),
        ):
            with self.subTest(what):
                said = [e["problem"] for e in self.red(changed, base, cargo)["entries"] if e["check"] == "R4"]
                self.assertEqual(said, [f"test `tests::is_one` {FAILED}"])

    def test_a_module_below_a_project_dir_gets_its_own_result(self):
        base = {"app/Cargo.toml": toml("app"), "app/src/lib.rs": "mod cart;\n" + one(), "app/src/cart.rs": one()}
        cargo = Cargo([{"tests::is_one": "src/lib.rs", "cart::tests::is_one": "src/cart.rs"}])
        self.assertEqual(self.r4({"app/src/cart.rs": one("1", "2")}, base, cargo, "app"), {"app/src/cart.rs": FAILED})


class DiscoveryOff(Case):
    """`autotests = false`, or `autobins = false`: of the files in tests/, or in src/bin/, cargo builds those alone that
    Cargo.toml names. The new test fails; src/lib.rs has a passing one of its name."""

    def test_a_file_there_is_a_crate_root_only_when_cargo_toml_names_it(self):
        test, tool = '[[test]]\nname = "all"\n', '[[bin]]\nname = "tool"\n'
        for what, auto, tables, files, built, file, said in (
            ("its table has its name", "tests", test, {}, "tests::is_one", "tests/all.rs", FAILED),
            ("the same for a binary", "bins", tool, {}, "tests::is_one", "src/bin/tool.rs", FAILED),
            ("a module of that one", "tests", test, {"tests/all.rs": "mod orders;\n"},
             "orders::tests::is_one", "tests/orders.rs", FAILED),
            ("a module of a binary", "bins", tool + 'path = "src/bin/tool.rs"\n', {"src/bin/tool.rs": "mod args;\n"},
             "args::tests::is_one", "src/bin/args.rs", FAILED),
            ("a #[path] names it", "tests", test, {"tests/all.rs": '#[path = "orders_v2.rs"]\nmod orders;\n'},
             "orders::tests::is_one", "tests/orders_v2.rs", NOT_RUN),
            ("no line declares it", "tests", test, {"tests/all.rs": ""}, None, "tests/orders.rs", NOT_RUN),
            ("the package has its name", "tests", test, {"tests/all.rs": ""}, None, "tests/shop.rs", NOT_RUN),
            ("a binary has its name", "tests", test + tool, {"tests/all.rs": ""}, None, "tests/tool.rs", NOT_RUN),
            ("the table of its name has another file", "tests", '[[test]]\nname = "all"\npath = "qa/all.rs"\n',
             {"qa/all.rs": ""}, None, "tests/all.rs", NOT_RUN),
        ):
            with self.subTest(what):
                base = {"Cargo.toml": toml("shop", tables).replace("edition", f"# ours\nauto{auto} = false\nedition"),
                        "src/lib.rs": one(), **files}
                cargo = Cargo([{"tests::is_one": "src/lib.rs"}, {built: file} if built else {}])
                self.assertEqual(self.r4({file: one("1", "2")}, base, cargo), {file: said})


class RealCargo(Case):
    def test_the_real_cargo_gives_each_test_its_own_result(self):
        """OwnResult's pull request on this machine's cargo, each test run once: Cargo and LISTED are like it. A machine
        without cargo has no result, and no entry."""
        files = [*MODULES, *ROOTS, "crates/app/src/lib.rs", "crates/app/src/cart.rs"]
        changed = {f: PROJECT[f].replace("(1, 1)", "(1, 2)" if f in files[::2] else "(2, 2)") for f in files}
        with mock.patch.object(red, "TEST_RUNS", 1):
            said = self.r4({**changed, "src/lost.rs": one("1", "2")}, PROJECT, red.default_runner())
        want = {**dict.fromkeys(files[::2], "failed 1 of 1 runs at head (fail)"), "src/lost.rs": NOT_RUN}
        self.assertEqual(said, want if shutil.which("cargo") else {})


class OnTheBase(Case):
    def test_a_module_s_test_is_red_on_the_base(self):
        new = one("shop::price()", "2")
        got = self.red({"src/lib.rs": PROJECT["src/lib.rs"].replace("i32 { 1 }", "i32 { 2 }"), "tests/api/orders.rs": new,
                        "tests/common/mod.rs": "mod util;\n" + new})
        self.assertEqual(got["checks"]["R1"], {
            "status": "pass", "note": "2 of 2 new or changed test(s) fail on the base's production code"})
        self.assertEqual(got["entries"], [])


class NoName(Case):
    """the file's path does not say what cargo calls its module. The new test there fails, a passing one of another file
    has the name to expect, and R4 says that the test did not run."""

    def test_a_test_whose_module_no_plain_mod_line_names_did_not_run(self):
        for what, file, lines, taken, more in (
            ("no line declares it", "src/lost.rs", "// mod lost;\n", {"lost::tests::is_one": "src/lib.rs"}, {}),
            ("a #[path] names it", "src/vat.rs", '#[path = "vat.rs"]\nmod tax;\npub mod vat {}\n',
             {"vat::tests::is_one": "src/lib.rs"}, {}),
            ("a line elsewhere, none in the module above it", "src/cart/old.rs", "mod old;\n",
             {"cart::old::tests::is_one": "src/old.rs"}, {"src/old.rs": one()}),
            ("a line in a comment of Cargo.toml", "src/tax.rs", "", {},
             {"Cargo.toml": PROJECT["Cargo.toml"] + '[[bin]]\nname = "tax"\n# path = "src/tax.rs"\n'}),
            ("a #[path] gave its name to another file", "src/tax.rs", '#[path = "vat.rs"]\npub(crate) mod tax;\n',
             {"tax::tests::is_one": "src/vat.rs"}, {"src/vat.rs": one()}),
            ("one of two lines has a #[path]", "src/tax.rs",
             '#[cfg(unix)]\n#[path = "vat.rs"]\nmod tax;\n#[cfg(not(unix))]\nmod tax;\n',
             {"tax::tests::is_one": "src/vat.rs"}, {"src/vat.rs": one()}),
            ("the same, on some systems only", "src/tax.rs", '#[cfg_attr(unix, path = "vat.rs")]\npub mod tax;\n',
             {"tax::tests::is_one": "src/vat.rs"}, {"src/vat.rs": one()}),
            ("a #[path] names it in every test that has it", "tests/kit/mod.rs", "mod kit;\n",
             {"kit::tests::is_one": "src/kit.rs"},
             {"src/kit.rs": one(), "tests/more.rs": '#[path = "kit/mod.rs"]\nmod common;\n'}),
            ("it is not below a crate root", "shared/tax.rs", '#[path = "../shared/tax.rs"]\nmod tax;\n', {}, {}),
            ("a macro declares it", "src/tax.rs", "macro_rules! m { ($n:ident) => { mod $n; } }\nm!(tax);\n", {}, {}),
        ):
            with self.subTest(what):
                base = {**PROJECT, **more, "src/lib.rs": PROJECT["src/lib.rs"] + lines}
                self.assertEqual(self.r4({file: one("1", "2")}, base, Cargo(LISTED + [taken])), {file: NOT_RUN})


class Entry(Case):
    def test_an_entry_keeps_the_test_s_name_and_its_id(self):
        [e] = [e for e in self.red({"src/cart/tax.rs": one("1", "2")})["entries"] if e["check"] == "R4"]
        self.assertEqual((e["problem"], e["id"]), (
            f"test `tests::is_one` {FAILED}",
            "R4-" + hashlib.sha1(b"R4src/cart/tax.rsflaky:tests::is_one").hexdigest()[:8]))

    def test_a_project_dir_without_cargo_toml_is_named_in_the_hint(self):
        said = "error: could not find `Cargo.toml` in `/repo` or any parent directory"
        got = self.red({"src/cart/tax.rs": one("2", "2")}, {f: PROJECT[f] for f in PROJECT if f.startswith("src/")},
                       lambda argv, cwd: (101, said))
        self.assertEqual([(e["problem"], e["hint"].split("; ")[-1]) for e in got["entries"] if e["check"] == "R4"], [
            (f"test `tests::is_one` cannot run at head: {said}", "no Cargo.toml in .: set project-dir")])


class Command(unittest.TestCase):
    """RustAdapter.test_argv, for the test `x` of a file"""

    def argv(self, files, *asked, cmd="cargo test"):
        """the command after `cargo test` for each file asked for, in a checkout of these files"""
        with tempfile.TemporaryDirectory() as crate:
            for file, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(crate, file)), exist_ok=True)
                with open(os.path.join(crate, file), "wb") as f:
                    f.write(text)
            adapter = RustAdapter().in_crate(crate)
            return [adapter.test_argv(cmd, file, "x")[2:] for file in asked]

    def test_without_a_checkout_the_path_gives_the_name(self):
        self.assertEqual(RustAdapter().test_argv("cargo test --all-features", "src/cart/mod.rs", "tests::x"),
                         ["cargo", "test", "--all-features", "--", "--exact", "cart::tests::x"])

    def test_in_a_checkout_its_mod_lines_give_the_name(self):
        files = {"src/lib.rs": b"// caf\xe9\nmod cart;\n", "src/cart.rs": b"", APP: b"",
                 "crates/app/src/lib.rs": b"mod cart;\n", "crates/app/src/cart.rs": b""}
        self.assertEqual(self.argv(files, "src/cart.rs", "src/lost.rs", "crates/app/src/cart.rs"), [
            ["--", "--exact", "cart::x"],
            ["--", "--exact", "src/lost.rs::x"],  # no test has such a name: nothing runs
            ["--manifest-path", APP, "--", "--exact", "cart::x"]])

    def test_a_command_s_own_options_stay_where_they_are(self):
        """a member's module: the package's option goes before the command's own `--`, and not beside one of the kind"""
        files = {APP: b"", "crates/app/src/lib.rs": b"mod cart;\n", "crates/app/src/cart.rs": b""}
        for options, want in (
            ("--workspace -- --test-threads=1",
             ["--workspace", "--manifest-path", APP, "--", "--test-threads=1", "--", "--exact", "cart::x"]),
            (f"--manifest-path {APP}", ["--manifest-path", APP, "--", "--exact", "cart::x"]),
            (f"--manifest-path={APP} -q", [f"--manifest-path={APP}", "-q", "--", "--exact", "cart::x"]),
        ):
            with self.subTest(options):
                self.assertEqual(self.argv(files, "crates/app/src/cart.rs", cmd="cargo test " + options), [want])

    def test_a_member_s_crate_root_runs_in_its_own_package_where_cargo_test_leaves_members_out(self):
        package, workspace = toml("shop"), '[workspace]\nmembers = ["crates/app"]\n'
        for manifest, alone in (
            (package + workspace, True),
            (package + workspace.replace("app", "*"), True),
            (package + "[dependencies]\napp = { path = './crates/app/' }\n", True),
            (package + '[dev-dependencies.app]\nversion = "1"\npath = "crates/app"\n', True),
            (workspace + '[workspace.package]\nedition = "2021"\n', False),  # no package there: it runs every member
            (package + workspace + 'default-members = ["."]\n', True),
            (workspace + 'default-members = ["crates/api"]\n', True),
            (package + workspace + 'default-members = [".", "crates/*"]\n', False),
            # left out of the workspace on purpose: a package of its own, which cargo test there never runs
            (package + '[workspace]\nexclude = [\n    "crates/app",\n]\n', True),
            ('[workspace]\nmembers = ["crates/api"]\nexclude = ["./crates/app/"]\n', True),
            (package + '[workspace]\n[lints]\nexclude = ["crates/app"]\n', False),  # another table's
            ("", False),
            # it is no member, and cargo refuses it: named in no `members` and by no path dependency
            (package + "[workspace]\n", False),
            (package + 'exclude = ["crates/app"]\n[workspace]\n', False),
            (package + '[workspace]\nmembers = [\n    "crates/api",\n    # "crates/app",\n]\n', False),
            (package + '[workspace]\n[patch.crates-io]\napp = { path = "crates/app" }\n', False),
            (package + '[workspace]\n[dependencies]\nserde = "*"\n', False),
        ):
            with self.subTest(manifest):
                files = {"Cargo.toml": manifest.encode(), APP: b"", "crates/app/tests/it.rs": b""}
                self.assertEqual(self.argv(files, "crates/app/tests/it.rs"), [
                    (["--manifest-path", APP] if alone else []) + ["--", "--exact", "x"]])


if __name__ == "__main__":
    unittest.main()
