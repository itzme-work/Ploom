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

            for file in ("proxy_windows.rs", "windows.rs", "system_proxy.rs", "tray.rs", "new_windows.rs"):
                path = Path(tmp, "apps/client/src-tauri/src", file)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                git("add", ".")
                git("commit", "-qm", file)
                known = file != "new_windows.rs"
                self.assertEqual(scope("push", "HEAD~1"), "full=false" if known else "full=true")
                self.assertNotIn(str(path.relative_to(tmp)), reuse["allowed"])
                self.assertEqual(str(path.relative_to(tmp)) in reuse["windows_only"], known)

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
            if url == "runs/456/jobs":
                return dict(jobs=[dict(name="windows-proxy", conclusion="success")])
            if url == "runs/456/artifacts":
                return dict(artifacts=[dict(name="windows-x64-core-debug",expired=False,digest="ok")])
            if url.endswith("/jobs"):
                return dict(jobs=[dict(name="build", conclusion="success")])
            if url.endswith("/artifacts"):
                return dict(artifacts=[dict(name=n, expired=False, digest="ok") for n in
                    ("emulator-apk", "android-arm64-debug", "libbox-arm64-source-and-library")])
            pages.append(url)
            return dict(workflow_runs=[{}]*20 if url.endswith("page=1") else [dict(run, head_sha="bad"), dict(run,id=456), run])

        def git(_, op, *args):
            if "bad" in args:
                raise subprocess.CalledProcessError(1, "merge-base")
            return workflow if op == "show" else ""

        with patch.dict(find_run.__globals__, api=api, command=git):
            self.assertEqual(find_run(pr), (123, 456))
            self.assertEqual(len(pages), 2)
        for path in reuse["windows_only"]:
            def diff(*args):
                return path if args[1] == "diff" else git(*args)
            with patch.dict(find_run.__globals__, api=api, command=diff):
                self.assertEqual(find_run(pr), (123, None))
        missing = Mock(return_value=dict(workflow_runs=[{}]*20))
        with patch.dict(find_run.__globals__, api=missing):
            self.assertIsNone(find_run(pr))
            self.assertEqual(missing.call_count, 3)

    def test_signer_formats(self):
        for prefix, valid in [("Signer #1",True), ("V2 Signer:",True), ("V3.0 Signer:",True),
                              ("V3.1 Signer:",True), ("Unrecognized",False), ("invalid",False)]:
            result = subprocess.run(["bash","-c", """
source scripts/engine-lab/emulator-upgrade.sh
tools=signer
signer(){
  [[ $prefix != invalid ]] || return 1
  printf '%s certificate SHA-256 digest: %064d\\n' "$prefix" 1
}
fixture_cert fixture
"""], env=dict(os.environ, prefix=prefix), capture_output=True)
            self.assertEqual(result.returncode == 0,valid,prefix)

    def test_emulator_precondition(self):
        script = Path("scripts/engine-lab/emulator-upgrade.sh")
        self.assertNotIn("adb uninstall", script.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            for scenario in ["clean","existing","physical","unknown","wrong-api","adb-error",
                             "not-hosted","wrong-signer","different-bytes","fixture"]:
                result = subprocess.run(["bash","-c",r'''
source scripts/engine-lab/emulator-upgrade.sh
export PLOOM_RUNNER=github-hosted GITHUB_ACTIONS=true GITHUB_REPOSITORY=itzme-work/Ploom
export ANDROID_SERIAL=emulator-5554 PLOOM_EXPECTED_API=35
if [[ $scenario == not-hosted ]]; then PLOOM_RUNNER=self-hosted; fi
adb() {
  case "$*" in
    get-serialno) echo "$ANDROID_SERIAL";;
    "shell getprop ro.kernel.qemu") [[ $scenario == physical ]] && echo 0 || echo 1;;
    "shell getprop ro.build.version.sdk") [[ $scenario == wrong-api ]] && echo 34 || echo 35;;
    "shell am get-current-user") echo 0;;
    "shell pm list packages -u")
      [[ $scenario != adb-error ]] || return 1
      echo package:android
      if [[ $scenario == existing ]]; then echo "package:$pkg"; fi
      if [[ $scenario == unknown ]]; then echo Error; fi;;
    "shell pm path "*) echo package:/data/app/test/base.apk;;
    pull*) echo synthetic > "$3";;
    *) exit 90;;
  esac
}
fixture_cert(){
  if [[ $scenario == wrong-signer && $1 == *installed.apk ]]; then printf '%064d' 1; else printf '%064d' 2; fi
}
require_empty_fixture
echo synthetic > "$tmp/test.apk"
if [[ $scenario == different-bytes ]]; then echo changed >> "$tmp/test.apk"; fi
verify_fixture "$tmp/test.apk"
'''], env=dict(os.environ, scenario=scenario, tmp=tmp), capture_output=True)
                self.assertEqual(result.returncode == 0, scenario in ("clean","fixture"), scenario)
                self.assertNotEqual(result.returncode, 90)


if __name__ == "__main__":
    unittest.main()
