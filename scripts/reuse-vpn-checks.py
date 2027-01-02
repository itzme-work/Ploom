"""Reuse only same-PR debug packages for changes isolated to the test harness or Windows. Fail closed to a fresh build."""
import json
import os
from pathlib import Path
import subprocess
import yaml

workflow = ".github/workflows/libbox.yml"
allowed = {workflow, "scripts/test-vpn-ci.py", "scripts/vpn-scope.sh", "scripts/engine-lab/android-installed.sh", "scripts/reuse-vpn-checks.py", "apps/client/e2e/android-vpn.mjs", "apps/client/e2e/android-webview.mjs", "apps/client/e2e/android-library.mjs", "scripts/engine-lab/emulator-upgrade.sh"}
windows_only = {"apps/client/src-tauri/src/"+file for file in ("tray.rs", "windows.rs", "system_proxy.rs")} | {"apps/client/src-tauri/src/proxy_windows.rs", "apps/client/e2e/windows-local.mjs",
                "scripts/windows-core/helper/main_windows.go"}
def command(*args):
    return subprocess.check_output(args, text=True, timeout=25)

def api(path):
    return json.loads(command("gh", "api", "repos/"+os.environ["GITHUB_REPOSITORY"]+"/actions/"+path))

def inputs(source):
    # Preserve YAML scalar types and compare runner, matrix, env and all steps.
    config = yaml.safe_load(source)
    jobs = config.pop("jobs")
    return config, (jobs["scope"], jobs["build"]), jobs["windows-proxy"]

def find_run(pr):
    current = inputs(Path(workflow).read_text())
    for page in range(1, 4):
        runs = api(f"workflows/libbox.yml/runs?event=pull_request&per_page=20&page={page}")["workflow_runs"]
        for run in runs:
            try:
                result = candidate(pr, run, current)
            except (KeyError, ValueError, TypeError, subprocess.SubprocessError, yaml.YAMLError):
                # Missing history, deleted forks and incomplete artifacts are not evidence of a match.
                continue
            if result:
                return result
        if len(runs) < 20:
            break

def candidate(pr, run, current):
    if run["status"] != "completed" or run["head_repository"]["full_name"] != os.environ["GITHUB_REPOSITORY"]:
        return None
    if not any(item["number"] == pr["number"] and item["base"]["sha"] == pr["base"]["sha"] for item in run["pull_requests"]):
        return None
    sha = run["head_sha"]
    command("git","merge-base","--is-ancestor",sha,pr["head"]["sha"])
    changes = set(command("git","diff","--name-only",sha,pr["head"]["sha"]).splitlines())
    if not changes <= allowed | windows_only:
        return None
    old = inputs(command("git","show",sha+":"+workflow))
    if old[:2] != current[:2]:
        return None
    prefix = f'runs/{run["id"]}/'
    passed = {j["name"] for j in api(prefix+"jobs")["jobs"] if j["conclusion"] == "success"}
    if "build" not in passed:
        return None
    live = {a["name"] for a in api(prefix+"artifacts")["artifacts"] if not a["expired"] and a.get("digest")}
    if {"emulator-apk","android-arm64-debug","libbox-arm64-source-and-library"} <= live:
        windows = (not changes.intersection(windows_only) and "windows-proxy" in passed
                   and "windows-x64-core-debug" in live
                   and old[2] == current[2])
        return run["id"], windows

if __name__ == "__main__":
    try:
        prior = find_run(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["pull_request"])
    except (KeyError, ValueError, TypeError, subprocess.SubprocessError, yaml.YAMLError):
        print("Could not establish provenance. Building fresh packages.")
    else:
        if prior:
            prior, windows = prior
            with open(os.environ["GITHUB_OUTPUT"],"a") as out:
                print(f"prior={prior}",file=out)
                print(f"windows={str(windows).lower()}",file=out)
            with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as out:
                print(f"Unchanged Android debug packages from [run {prior}](https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{prior}).",file=out)
