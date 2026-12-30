"""The small Rust pull requests that samples.py puts through R1 and R4 (`mech-review.py red`), on the real cargo: ways
to lay out a Rust repo, each with the answer that ekit should give.

To add one, append a case(...) to a list that CASES holds (tests/py/test_samples.py has their number):
  name     the setup in plain words: samples.py prints it when an answer changes
  base     the files of the base branch, {path: text}
  change   the files the pull request writes; None deletes one
  answer   what R4 should say of the new and changed tests: {file: FAILS} or {file: NOT_RUN}. A file that is not in it:
           its tests pass, so {} is a pull request with nothing to report
  project  its project-dir input, when it is not the root of the repo
  command  its test-command input, when it is not ekit's own
  r1       "pass" where the pull request has a test that fails on the base, as those of shop() do; else R1 is not judged
The answer is what is right, not what ekit says today: a case that is wrong today is one that samples.py lists as known.
Write each test with plain_test() or unit_test(): samples.py counts them, and no answer is right unless R4 ran all.
"""
import re

FAILS, NOT_RUN = "fails", "did not run"  # it ran and failed; cargo does not build it in this setup, or ekit cannot tell
PASSING, FAILING = "1, 1", "1, 2"  # the two sides of a test's assert_eq!
IGNORED = {".gitignore": "target\nCargo.lock\n"}


def case(name, base, change, answer, project=".", command=None, r1=None):
    return {"name": name, "base": {**IGNORED, **base}, "change": change, "answer": answer, "project": project,
            "command": command, "r1": r1}


def package(name, more="", keys=""):
    """a Cargo.toml: `keys` go into [package], `more` after it"""
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n{keys}edition = "2021"\n{more}'


def plain_test(name, sides=PASSING):
    return f"\n#[test]\nfn {name}() {{ assert_eq!({sides}); }}\n"


def unit_test(name, sides=PASSING):
    """the test in the file's own `mod tests`: its name is tests::<name>, whichever file it is in"""
    return f"\n#[cfg(test)]\nmod tests {{\n    #[allow(unused_imports)]\n    use super::*;{plain_test(name, sides)}}}\n"


def new_tests(case):
    """how many tests the pull request adds or changes"""
    def tests(text):
        return re.findall(r"#\[test\]\s+fn (\w+)(.*)", text or "")
    return sum(found not in tests(case["base"].get(path))
               for path, text in case["change"].items() for found in tests(text))


# One package, `shop`. The pull request changes what total() gives, and a test in tests/ fails without that change.
TOTAL, NEW_TOTAL = (f"pub fn total(a: i32, b: i32) -> i32 {{ {result} }}\n" for result in ("a * b", "a * b + 1"))
VAT = "pub fn vat(a: i32) -> i32 { a / 4 }\n"
SHOP_LIB = "pub mod cart;\npub fn one() -> i32 { 1 }\n"
OLD_TEST, NEW_TEST = (plain_test(name, f"shop::cart::total(3, 4), {result}")
                      for name, result in (("total_is_product", 12), ("total_adds_one", 13)))
ADDS_ONE = unit_test("adds_one", "total(3, 4), 13")
IS_TWO = "fn two() -> i32 { 2 }\nfn main() { two(); }\n" + unit_test("is_two", "two(), 2")


def shop(name, base, change, answer):
    return case(name, {"Cargo.toml": package("shop"), "src/lib.rs": SHOP_LIB + unit_test("is_one", "one(), 1"),
                       "tests/shop.rs": OLD_TEST, **base}, {"tests/shop.rs": NEW_TEST, **change}, answer, r1="pass")


SHOP = [
    shop("a test in src/cart.rs", {"src/cart.rs": TOTAL}, {"src/cart.rs": NEW_TOTAL + ADDS_ONE}, {}),
    shop("a test in src/cart/mod.rs", {"src/cart/mod.rs": TOTAL}, {"src/cart/mod.rs": NEW_TOTAL + ADDS_ONE}, {}),
    shop("a test in src/cart/tax.rs, a module in a module",
         {"src/cart/mod.rs": "pub mod tax;\n" + TOTAL, "src/cart/tax.rs": VAT},
         {"src/cart/mod.rs": "pub mod tax;\n" + NEW_TOTAL, "src/cart/tax.rs": VAT + unit_test("quarter", "vat(8), 2")},
         {}),
    shop("a test in a module inside the test module of src/cart.rs", {"src/cart.rs": TOTAL},
         {"src/cart.rs": NEW_TOTAL + "\n#[cfg(test)]\nmod tests {\n    mod deep {\n        use super::super::*;"
                         + plain_test("adds_one", "total(3, 4), 13") + "    }\n}\n"}, {}),
    shop("the new test in src/cart.rs fails, one in src/lib.rs has its name and passes", {"src/cart.rs": TOTAL},
         {"src/cart.rs": NEW_TOTAL + unit_test("is_one", "total(3, 4), 99")}, {"src/cart.rs": FAILS}),
    shop("the changed test in src/lib.rs fails, the changed one in src/cart.rs has its name and passes",
         {"src/cart.rs": TOTAL + unit_test("is_one", "total(1, 1), 1")},
         {"src/lib.rs": SHOP_LIB + unit_test("is_one", "one(), 7"),
          "src/cart.rs": NEW_TOTAL + unit_test("is_one", "total(1, 1), 2")}, {"src/lib.rs": FAILS}),
    shop("a test in src/lib.rs, outside its test module", {"src/cart.rs": TOTAL},
         {"src/cart.rs": NEW_TOTAL,
          "src/lib.rs": SHOP_LIB + unit_test("is_one", "one(), 1") + plain_test("still_one", "one(), 1")}, {}),
    shop("a test in src/main.rs", {"src/cart.rs": TOTAL, "src/main.rs": "fn main() {}\n"},
         {"src/cart.rs": NEW_TOTAL, "src/main.rs": IS_TWO}, {}),
    shop("a test in src/bin/tool.rs", {"src/cart.rs": TOTAL, "src/bin/tool.rs": "fn main() {}\n"},
         {"src/cart.rs": NEW_TOTAL, "src/bin/tool.rs": IS_TWO}, {}),
    shop("a test in tests/shop.rs", {"src/cart.rs": TOTAL}, {"src/cart.rs": NEW_TOTAL}, {}),
    shop("a test in tests/api/cart.rs, a module of the test crate tests/api/main.rs",
         {"src/cart.rs": TOTAL, "tests/api/main.rs": "mod cart;\n", "tests/api/cart.rs": OLD_TEST},
         {"src/cart.rs": NEW_TOTAL, "tests/api/cart.rs": NEW_TEST, "tests/shop.rs": None}, {}),
    # ekit does not follow #[path]: it should say that the test did not run, and never pass it for its namesake
    shop("the new test in a file that #[path] names fails, one in src/lib.rs has its name and passes",
         {"src/lib.rs": '#[path = "impl_of_cart.rs"]\n' + SHOP_LIB + unit_test("is_one", "one(), 1"),
          "src/impl_of_cart.rs": TOTAL},
         {"src/impl_of_cart.rs": NEW_TOTAL + unit_test("is_one", "total(3, 4), 99")}, {"src/impl_of_cart.rs": NOT_RUN}),
    case("the package is a workspace member, and project-dir is the workspace",
         {"Cargo.toml": '[workspace]\nmembers = ["crates/app"]\nresolver = "2"\n',
          "crates/app/Cargo.toml": package("shop"), "crates/app/src/cart.rs": TOTAL,
          "crates/app/src/lib.rs": SHOP_LIB + unit_test("is_one", "one(), 1"), "crates/app/tests/shop.rs": OLD_TEST},
         {"crates/app/src/cart.rs": NEW_TOTAL + ADDS_ONE, "crates/app/tests/shop.rs": NEW_TEST}, {}, r1="pass"),
]

# One package whose Cargo.toml says what cargo builds.
HAS_NAME = unit_test("it_works")  # a passing namesake of the test the pull request adds
SAME_NAME_FAILS = unit_test("it_works", FAILING)
ONE_TEST_CRATE = package("shop", '[[test]]\nname = "all"\npath = "tests/all.rs"\n', keys="autotests = false\n")
ONE_BINARY = package("shop", '[[bin]]\nname = "tool"\npath = "src/bin/tool.rs"\n', keys="autobins = false\n")
TARGETS = [
    # as with #[path] above
    case("autotests is off, the test crate takes the file in by #[path]: its test fails, src/lib.rs has the name",
         {"Cargo.toml": ONE_TEST_CRATE, "src/lib.rs": HAS_NAME, "tests/orders_v2.rs": "",
          "tests/all.rs": '#[path = "orders_v2.rs"]\nmod orders;\n'},
         {"tests/orders_v2.rs": SAME_NAME_FAILS}, {"tests/orders_v2.rs": NOT_RUN}),
    # no `mod orders;` in tests/all.rs: cargo never builds the new file
    case("autotests is off, no test crate has the new file: its test fails, src/lib.rs has the name",
         {"Cargo.toml": ONE_TEST_CRATE, "src/lib.rs": HAS_NAME, "tests/all.rs": plain_test("a")},
         {"tests/orders.rs": SAME_NAME_FAILS}, {"tests/orders.rs": NOT_RUN}),
    case("autobins is off, src/bin/args.rs is a module of src/bin/tool.rs: its test fails, src/lib.rs has the name",
         {"Cargo.toml": ONE_BINARY, "src/lib.rs": HAS_NAME, "src/bin/tool.rs": "mod args;\nfn main() {}\n",
          "src/bin/args.rs": ""}, {"src/bin/args.rs": SAME_NAME_FAILS}, {"src/bin/args.rs": FAILS}),
    # nobody turns the feature on, so cargo builds tests/v2 as an empty crate
    case("a test crate behind a feature that is off: its test fails, another test crate has the same full name",
         {"Cargo.toml": package("shop", "[features]\nv2 = []\n"), "src/lib.rs": "",
          "tests/v1/main.rs": "mod cart;\n", "tests/v1/cart.rs": plain_test("adds_one"),
          "tests/v2/main.rs": '#![cfg(feature = "v2")]\nmod cart;\n', "tests/v2/cart.rs": ""},
         {"tests/v2/cart.rs": plain_test("adds_one", FAILING)}, {"tests/v2/cart.rs": NOT_RUN}),
    # the fixture is a package of its own, which no cargo command of this repo builds
    case("[package] has an exclude for tests/fixtures: a package in there gets a test, and one in tests/zz.rs fails",
         {"Cargo.toml": package("shop", "[workspace]\n", keys='exclude = ["tests/fixtures/*"]\n'),
          "src/lib.rs": HAS_NAME, "tests/fixtures/f/Cargo.toml": package("f"), "tests/fixtures/f/src/lib.rs": "",
          "tests/zz.rs": ""},
         {"tests/fixtures/f/src/lib.rs": unit_test("fixture"), "tests/zz.rs": plain_test("other", FAILING)},
         {"tests/fixtures/f/src/lib.rs": NOT_RUN, "tests/zz.rs": FAILS}),
    case("two test files listed on one line of Cargo.toml, `test = [{..}, {..}]`: a test in the first",
         {"Cargo.toml": 'test = [{ name = "qa", path = "qa/a.rs" }, { name = "qb", path = "qb/b.rs" }]\n'
                        + package("shop"), "src/lib.rs": "", "qa/a.rs": "", "qb/b.rs": ""},
         {"qa/a.rs": plain_test("r")}, {}),
]

# Several packages: crates/app and crates/api, each with a module `cart`. The pull request changes a test of app.
APP, APP_CART, API_CART = "crates/app/src/lib.rs", "crates/app/src/cart.rs", "crates/api/src/cart.rs"
MEMBERS = {"crates/app/Cargo.toml": package("app"), APP: "pub mod cart;\n", APP_CART: "",
           "crates/api/Cargo.toml": package("api"), "crates/api/src/lib.rs": "pub mod cart;\n", API_CART: ""}
ALL_CRATES = '[workspace]\nmembers = ["crates/*"]\n'
ONLY_API = '[workspace]\nmembers = ["crates/api"]\n'
PASSES_IN_APP = {APP: "pub mod cart;\n" + unit_test("new_one")}
FAILS_IN_APP = {APP: "pub mod cart;\n" + SAME_NAME_FAILS}


def with_root(workspace):
    """the members, in a workspace whose root is a package too: its src/lib.rs has the name tests::it_works"""
    return {**MEMBERS, "Cargo.toml": package("shop", workspace), "src/lib.rs": HAS_NAME}


def without_root(more=""):
    return {**MEMBERS, "Cargo.toml": ALL_CRATES + 'resolver = "2"\n' + more}


WORKSPACES = [
    case("the test command is `cargo test --workspace -- --test-threads=1`: a test in a module of a member",
         with_root(ALL_CRATES), {APP_CART: unit_test("new_one")}, {},
         command="cargo test --workspace -- --test-threads=1"),
    case("the test command is `cargo test --workspace -- --test-threads=1`: a test in the src/lib.rs of a member",
         with_root(ALL_CRATES), PASSES_IN_APP, {}, command="cargo test --workspace -- --test-threads=1"),
    case("the test command is `cargo test --manifest-path crates/app/Cargo.toml`: a test in app's src/lib.rs",
         with_root(ALL_CRATES), PASSES_IN_APP, {}, command="cargo test --manifest-path crates/app/Cargo.toml"),
    # api's test does not run app's: ekit should say so, and never pass it for its namesake in api
    case("the test command is `cargo test -p api`: a test in app fails, one in api has the same full name",
         {**with_root(ALL_CRATES), API_CART: HAS_NAME}, {APP_CART: SAME_NAME_FAILS}, {APP_CART: NOT_RUN},
         command="cargo test -p api"),
    case("the workspace excludes app: a test in its src/lib.rs",
         with_root(ONLY_API + 'exclude = ["crates/app"]\n'), PASSES_IN_APP, {}),
    case("the workspace excludes app: a test in its src/lib.rs fails, the root's src/lib.rs has the name",
         with_root(ONLY_API + 'exclude = ["crates/app"]\n'), FAILS_IN_APP, {APP: FAILS}),
    case("the workspace excludes app and has no root package: a test in app fails, api's src/lib.rs has the name",
         {**without_root('exclude = ["crates/app"]\n'), "crates/api/src/lib.rs": "pub mod cart;\n" + HAS_NAME},
         FAILS_IN_APP, {APP: FAILS}),
    case("default-members is the root alone: a test in the src/lib.rs of a member",
         with_root(ALL_CRATES + 'default-members = ["."]\n'), PASSES_IN_APP, {}),
    case("default-members is the root alone: a test in a member fails, the root's src/lib.rs has the name",
         with_root(ALL_CRATES + 'default-members = ["."]\n'), FAILS_IN_APP, {APP: FAILS}),
    # cargo makes a path dependency inside the workspace's folder a member of it
    case("app is a member only as a path dependency of api: its test fails, the root's src/lib.rs has the name",
         {**with_root(ONLY_API),
          "crates/api/Cargo.toml": package("api", '[dependencies]\napp = { path = "../app" }\n')},
         FAILS_IN_APP, {APP: FAILS}),
    # the change is outside the project that ekit was asked to test
    case("project-dir is the package app: a test of the package around it fails, one in app has the same full name",
         {"Cargo.toml": package("shop"), "src/lib.rs": "mod cart;\n", "src/cart.rs": "",
          "app/Cargo.toml": package("app"), "app/src/lib.rs": "mod cart;\n", "app/src/cart.rs": HAS_NAME},
         {"src/cart.rs": SAME_NAME_FAILS}, {"src/cart.rs": NOT_RUN}, project="app"),
    # app needs a feature of util that only api turns on: `cargo test` builds it, `cargo test -p app` does not
    case("a member that builds only together with the whole workspace: a test in one of its modules",
         {**without_root(), "crates/util/Cargo.toml": package("util", "[features]\nextra = []\n"),
          "crates/util/src/lib.rs": '#[cfg(feature = "extra")]\npub fn extra() -> i32 { 1 }\n',
          "crates/api/Cargo.toml": package(
              "api", '[dependencies]\nutil = { path = "../util", features = ["extra"] }\n'),
          "crates/app/Cargo.toml": package("app", '[dependencies]\nutil = { path = "../util" }\n'),
          APP_CART: "pub fn b() -> i32 { util::extra() }\n"},
         {APP_CART: "pub fn b() -> i32 { util::extra() }\n" + unit_test("new_one")}, {}),
    case("the Cargo.toml of a member names a test file outside its own folder, ../../qa/app.rs: a test in it",
         {**without_root(), "qa/app.rs": "",
          "crates/app/Cargo.toml": package("app", '[[test]]\nname = "qa"\npath = "../../qa/app.rs"\n')},
         {"qa/app.rs": plain_test("r")}, {}),
]
CASES = SHOP + TARGETS + WORKSPACES
