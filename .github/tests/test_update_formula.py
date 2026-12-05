"""Run the updater's real shell gate with controlled PyPI/GitHub responses."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / "workflows/update-formula.yml"
HEAD_SHA = "931003bba9248f73fc306e334068702375ea38cc"
PR_URL = "https://github.com/swisspra/homebrew-tap/pull/8"


class UpdateGateTests(unittest.TestCase):
    def run_gate(self, current="4.1.1", pr="", gh_exit=0):
        # Extract the literal shell from this stable step, without a YAML dependency.
        step = WORKFLOW.read_text().split("        id: check\n", 1)[1]
        step = step.split("\n      -", 1)[0]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Formula").mkdir()
            (root / "Formula/onboard-memory.rb").write_text(
                f'  url "https://files.pythonhosted.org/onboard_memory_mcp-{current}.tar.gz"\n'
            )
            stubs = root / "bin"
            stubs.mkdir()
            commands = {
                "curl": 'import json; print(json.dumps({"info": {"version": "4.2.0"}}))',
                "gh": """import json, os, sys
from pathlib import Path
Path(os.environ["GH_CALLS"]).write_text(json.dumps(sys.argv[1:]))
print(os.environ["GH_RESPONSE"])
sys.exit(int(os.environ["GH_EXIT"]))
""",
            }
            for name, body in commands.items():
                command = stubs / name
                command.write_text(f"#!{sys.executable}\n{body}\n")
                command.chmod(0o755)
            output = root / "output"
            summary = root / "summary"
            calls = root / "calls"
            environment = dict(
                os.environ,
                PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
                GH_TOKEN="test-token",
                GH_RESPONSE=pr,
                GH_EXIT=str(gh_exit),
                GH_CALLS=str(calls),
                GITHUB_OUTPUT=str(output),
                GITHUB_STEP_SUMMARY=str(summary),
            )
            result = subprocess.run(
                ["bash", "-c", script], cwd=root, env=environment,
                text=True, capture_output=True, timeout=10,
            )
            outputs = dict(
                line.split("=", 1) for line in output.read_text().splitlines()
            ) if output.exists() else {}
            return (
                result, outputs,
                summary.read_text() if summary.exists() else "",
                json.loads(calls.read_text()) if calls.exists() else None,
            )

    def test_existing_pr_preserves_reviewed_head(self):
        result, outputs, summary, query = self.run_gate(
            pr=f"8\t{PR_URL}\t{HEAD_SHA}"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs.get("changed"), "false")
        self.assertIn(PR_URL, summary)
        self.assertIn(HEAD_SHA, summary)
        self.assertEqual(query[:2], ["pr", "list"])
        for flag, expected in (("--state", "open"), ("--head", "onboard-memory-4.2.0"), ("--base", "main")):
            self.assertEqual(query[query.index(flag) + 1], expected)

    def test_no_open_pr_allows_initial_generation(self):
        result, outputs, _, query = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs.get("changed"), "true")
        self.assertEqual(outputs.get("latest"), "4.2.0")
        self.assertIsNotNone(query)

    def test_failed_pr_lookup_fails_closed(self):
        result, outputs, _, _ = self.run_gate(gh_exit=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(outputs.get("changed"), "true")

    def test_current_release_skips_lookup_and_generation(self):
        result, outputs, _, query = self.run_gate(current="4.2.0", gh_exit=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(outputs.get("changed"), "false")
        self.assertIsNone(query)


if __name__ == "__main__":
    unittest.main()
