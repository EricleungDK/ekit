"""doctor on a repo that has just adopted mech-review with an adapter file of its own (#137): its one `confirm` entry
(doctor trial-runs the built-in stacks only) is a thing to confirm, not a failure, so doctor exits 0; any `fail` still
exits 1. `--stack` takes the stack a repo adapter file or the stack plan names, and still refuses one nothing declares.
Through `cli.main(["doctor", ...])`, read-only (`--no-trial`)."""
import json
import os
import tempfile
import unittest

import _kit
from test_adapter_cli import Repo
from test_ci_doctor_setup_detect import JAVA


def maven_adapter():
    with open(os.path.join(_kit.ROOT, "tests", "fixtures", "adapters", "maven.toml"), encoding="utf-8") as f:
        return f.read()


def jvm_adapter():
    """the same adapter under a name no build tool has (`maven` is one: --stack took it already)"""
    text = maven_adapter()
    assert 'name = "maven"' in text
    return text.replace('name = "maven"', 'name = "jvm"')


class AfterSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(os.path.join(tmp.name, "r"))

    def doctor(self, *flags):
        r = _kit.run_cli(["doctor", "--repo", self.repo.path, "--no-trial", *flags])
        return r.returncode, (json.loads(r.stdout) if r.stdout else None), r.stderr

    def test_a_report_of_confirm_entries_only_exits_0_and_lists_them_to_confirm(self):
        head = self.repo.commit(dict(JAVA, **{".ekit/adapters/maven.toml": maven_adapter()}), "setup")
        rc, env, _ = self.doctor()
        self.assertEqual(rc, 0)
        self.assertEqual([(e["severity"], e["file"]) for e in env["entries"]],
                         [("confirm", ".ekit/adapters/maven.toml")])
        self.assertEqual(env["summary"], f"ok {head} (1 to confirm)")

    def test_a_fail_entry_beside_a_confirm_still_exits_1(self):
        head = self.repo.commit(dict(JAVA, **{".ekit/adapters/maven.toml": maven_adapter(),
                                              ".ekit/adapters/broken.toml": "format = 1\n"}), "setup")
        rc, env, _ = self.doctor()
        self.assertEqual(rc, 1)
        self.assertEqual(sorted(e["severity"] for e in env["entries"]), ["confirm", "fail"])
        self.assertEqual(env["summary"], f"fail {head} (2 problems)")

    def test_a_fail_entry_alone_exits_1(self):
        self.repo.commit(JAVA, "no adapter")
        rc, env, _ = self.doctor()
        self.assertEqual((rc, [e["severity"] for e in env["entries"]]), (1, ["fail"]))

    def test_stack_takes_the_name_a_repo_adapter_file_declares(self):
        self.repo.commit(dict(JAVA, **{".ekit/adapters/jvm.toml": jvm_adapter()}), "setup")
        rc, env, err = self.doctor("--stack", "jvm")
        self.assertEqual((rc, env["detected"], env["mode"]), (0, {"stack": "jvm", "project_dir": "."}, "repair"), err)

    def test_stack_takes_the_name_of_an_adapter_file_the_plan_names(self):
        self.repo.commit(dict(JAVA, **{"ci/jvm.toml": jvm_adapter(), ".ekit/stack-plan.toml":
                                       '[[stack]]\nname = "api"\nfolder = "."\nadapter = "ci/jvm.toml"\n'
                                       'status = "current"\n'}), "setup")
        rc, env, err = self.doctor("--stack", "jvm")
        self.assertEqual((rc, env["detected"]), (0, {"stack": "jvm", "project_dir": "."}), err)

    def test_stack_takes_a_planned_adapter_file_not_written_yet_by_its_file_name(self):
        self.repo.commit({"README.md": "x\n", ".ekit/stack-plan.toml":
                          '[[stack]]\nname = "api"\nfolder = "."\nadapter = "ci/later.toml"\nstatus = "planned"\n'},
                         "planned")
        rc, env, err = self.doctor("--stack", "later")
        self.assertEqual(rc, 1, err)  # taken: doctor answers (no project for it yet), not argparse
        self.assertEqual([e["problem"] for e in env["entries"]], ["no project found for later"])

    def test_stack_on_a_repo_with_no_commit_is_the_git_error_not_a_choice_error(self):
        rc, env, err = self.doctor("--stack", "jvm")  # setUp's repo has no commit yet
        self.assertEqual((rc, env), (2, None))
        self.assertNotIn("invalid choice", err)
        self.assertIn("mech-review:", err)

    def test_stack_still_refuses_a_name_nothing_declares(self):
        self.repo.commit(dict(JAVA, **{".ekit/adapters/jvm.toml": jvm_adapter()}), "setup")
        rc, env, err = self.doctor("--stack", "gradlew")
        self.assertEqual((rc, env), (2, None))
        self.assertIn("argument --stack: invalid choice: 'gradlew'", err)
        self.assertIn("'jvm'", err)

    def test_stack_still_takes_a_built_in_and_a_build(self):
        self.repo.commit(JAVA, "no adapter")
        for name in ("python", "maven"):
            with self.subTest(name=name):
                rc, env, err = self.doctor("--stack", name, "--project-dir", ".")
                self.assertIsNotNone(env, err)


if __name__ == "__main__":
    unittest.main()
