"""Reuse only same-PR debug packages for a WebView test change. Fail closed to a fresh build."""
import json
import os
from pathlib import Path
import subprocess
import yaml

workflow = ".github/workflows/libbox.yml"
allowed = {workflow, "scripts/reuse-vpn-checks.py", "apps/client/e2e/android-vpn.mjs", "apps/client/e2e/android-webview.mjs", "apps/client/e2e/android-library.mjs", "scripts/engine-lab/emulator-upgrade.sh"}
def command(*args):
    return subprocess.check_output(args, text=True, timeout=25)

def api(path):
    return json.loads(command("gh", "api", "repos/"+os.environ["GITHUB_REPOSITORY"]+"/actions/"+path))

def find_run(pr):
    runs = api("workflows/libbox.yml/runs?event=pull_request&per_page=20")
    for run in runs["workflow_runs"]:
        if run["status"] != "completed" or run["head_repository"]["full_name"] != os.environ["GITHUB_REPOSITORY"]:
            continue
        if not any(item["number"] == pr["number"] and item["base"]["sha"] == pr["base"]["sha"] for item in run["pull_requests"]):
            continue
        sha = run["head_sha"]
        command("git","merge-base","--is-ancestor",sha,"HEAD")
        changes = set(command("git","diff","--name-only",sha,pr["head"]["sha"]).splitlines())
        if not changes <= allowed:
            continue
        old = yaml.safe_load(command("git","show",sha+":"+workflow))["jobs"]
        current = yaml.safe_load(Path(workflow).read_text())["jobs"]
        if any(old[name]["steps"] != current[name]["steps"] for name in ("build","windows-proxy")):
            continue
        prefix = f'runs/{run["id"]}/'
        passed = {j["name"] for j in api(prefix+"jobs")["jobs"] if j["conclusion"] == "success"}
        if not {"build","windows-proxy"} <= passed:
            continue
        live = {a["name"] for a in api(prefix+"artifacts")["artifacts"] if not a["expired"] and a.get("digest")}
        if {"emulator-apk","android-arm64-debug","windows-x64-core-debug","libbox-arm64-source-and-library"} <= live:
            return run["id"]

if __name__ == "__main__":
    try:
        prior = find_run(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["pull_request"])
    except (KeyError, ValueError, TypeError, subprocess.SubprocessError, yaml.YAMLError):
        print("Could not establish provenance. Building fresh packages.")
    else:
        if prior:
            with open(os.environ["GITHUB_OUTPUT"],"a") as out:
                print(f"prior={prior}",file=out)
            with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as out:
                print(f"Unchanged debug binaries and Windows checks from [run {prior}](https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{prior}).",file=out)
