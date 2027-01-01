"""Run from the checkout root."""
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

reuse = runpy.run_path("scripts/reuse-vpn-checks.py")
find_run = reuse["find_run"]
workflow = Path(reuse["workflow"]).read_text()


class Checks(unittest.TestCase):
    def test_scope(self):
        script = Path("scripts/vpn-scope.sh").resolve()
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=tmp, text=True).strip()

            git("init", "-q")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "test@example.invalid")
            for file in ["base", "apps/client/android/test", "docs"]:
                path = Path(tmp, file)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                git("add", ".")
                git("commit", "-qm", file)

            def scope(event, base):
                env = dict(os.environ, GITHUB_EVENT_NAME=event, BEFORE=base, PR_BASE=base,
                           GITHUB_SHA="HEAD", PR_HEAD="HEAD")
                return subprocess.check_output(["bash", script], cwd=tmp, env=env, text=True).strip()

            for event in ["push", "pull_request"]:
                self.assertEqual(scope(event, "HEAD~2"), "full=true")
                self.assertEqual(scope(event, "HEAD~1"), "full=false")
            self.assertEqual(scope("push", "0"*40), "full=true")
            self.assertEqual(scope("workflow_dispatch", "HEAD"), "full=true")

    def test_inputs(self):
        inputs = reuse["inputs"]
        base = inputs(workflow)
        for field in ["env: {ABI: arm}", "runs-on: different", "strategy: {matrix: {sdk: [35]}}"]:
            changed = workflow.replace("  build:\n", f"  build:\n    {field}\n")
            if field.startswith("runs-on"):
                changed = workflow.replace("ubuntu-latest", "different")
            self.assertNotEqual(base[:2], inputs(changed)[:2])
        self.assertNotEqual(base[2], inputs(workflow.replace("windows-2022", "different"))[2])
        self.assertNotEqual(base[0], inputs("env: {ABI: arm}\n"+workflow)[0])

    @patch.dict(os.environ, GITHUB_REPOSITORY="fixture")
    def test_search(self):
        pr = dict(number=27, base=dict(sha="base"), head=dict(sha="new"))
        run = dict(id=123, head_repository=dict(full_name="fixture"), status="completed",
                   head_sha="old", pull_requests=[pr])
        pages = []
        def api(url):
            if url.endswith("/jobs"):
                return dict(jobs=[dict(name="build", conclusion="success")])
            if url.endswith("/artifacts"):
                return dict(artifacts=[dict(name=n, expired=False, digest="ok") for n in
                    ("emulator-apk", "android-arm64-debug", "libbox-arm64-source-and-library")])
            pages.append(url)
            return dict(workflow_runs=[{}]*20 if url.endswith("page=1") else [dict(run, head_sha="bad"), run])

        def git(_, op, *args):
            if "bad" in args:
                raise subprocess.CalledProcessError(1, "merge-base")
            return workflow if op == "show" else ""

        with patch.dict(find_run.__globals__, api=api, command=git):
            self.assertEqual(find_run(pr), (123, False))
            self.assertEqual(len(pages), 2)
        missing = Mock(return_value=dict(workflow_runs=[{}]*20))
        with patch.dict(find_run.__globals__, api=missing):
            self.assertIsNone(find_run(pr))
            self.assertEqual(missing.call_count, 3)

    def test_emulator_precondition(self):
        script = Path("scripts/engine-lab/emulator-upgrade.sh").read_text()
        check = script[script.index("packages=$("):script.index('adb install "')]
        for packages, failure, expected in [("", 0, 0), ("package:test", 0, 0),
                                            ("package:test", 1, 1), ("Error", 0, 1), ("", 2, 1)]:
            result = subprocess.run(["bash", "-c", '''set -euo pipefail
pkg=test
adb() {
  if [[ $1 == shell ]]; then
    [[ $failure != 2 ]] || return 1
    echo "$packages"
  else
    [[ $packages == package:test && $failure == 0 ]] || return 1
    echo Success
  fi
}
'''+check], env=dict(os.environ, packages=packages, failure=str(failure)), capture_output=True)
            self.assertEqual(result.returncode, expected)


if __name__ == "__main__":
    unittest.main()
