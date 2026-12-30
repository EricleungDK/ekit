"""R3 for ts: a mutant's vitest run ends at its first failed test, which has caught the mutant (#321). vitest 0.30 ends
with an error on --bail, so an installed vitest that is not known to take it runs as before."""
import json
import unittest

import test_r3_cap

SUITE = "npx --no-install vitest run"
# Stryker's `run` keeps the config ekit wrote for it, before the worktree goes
KEEPS_CONFIG = """import os, shutil, sys
if sys.argv[1] == "run" and os.path.exists("stryker.conf.json"):
    shutil.copy("stryker.conf.json", os.environ["STUB_LOG"] + ".config")
"""


class Bail(test_r3_cap.TsCli):
    def setUp(self):
        super().setUp()
        with open(self.stub, "w") as f:
            f.write(KEEPS_CONFIG + test_r3_cap.TS_STUB)

    def config(self, package=None):
        """the Stryker config of a run with this node_modules/vitest/package.json (None: there is none)"""
        if package is not None:
            self.write("node_modules/vitest/package.json", package)
        self.assertEqual(self.cli()["checks"]["R3"]["status"], "pass")
        with open(self.log + ".config") as f:
            return json.load(f)

    def command(self, package=None):
        return self.config(package)["commandRunner"]["command"]

    def test_a_mutants_run_stops_at_the_first_failed_test(self):
        for version in ("1.0.0", "4.1.12", "5.0.5", "10.2.0", "5.2.0-beta.3"):
            self.assertEqual(self.command(json.dumps({"version": version})), SUITE + " --bail 1", version)

    def test_a_vitest_that_may_not_know_bail_runs_the_whole_suite(self):
        self.assertEqual(self.command(), SUITE)
        for package in ('{"version": "0.30.1"}', '{"version": "0.34.6"}', '{"version": "next"}', '{"version": 5}', "{"):
            self.assertEqual(self.command(package), SUITE, package)

    def test_the_rest_of_the_config_is_the_same_for_both(self):
        old, new = self.config(), self.config('{"version": "5.0.5"}')
        for config in (old, new):
            del config["commandRunner"]
            self.assertEqual(config, {"testRunner": "command", "coverageAnalysis": "off", "checkers": [],
                                      "reporters": ["json"], "thresholds": {"break": None}})


if __name__ == "__main__":
    unittest.main()
