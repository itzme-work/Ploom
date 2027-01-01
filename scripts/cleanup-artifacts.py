"""Conservative Ploom Actions inventory. No deletes without a reviewed ID and live checks."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys

REPO = "itzme-work/Ploom"
DEBUG = {"ploom-android-arm64-debug", "ploom-windows-x64-debug"}
PINS = {53028544822, 53028069730}
BASELINES = {18357116503, 18355404439}
LIMIT = 3


def api(path, delete=False):
    env = os.environ.copy()
    token = env.pop("VARIABLES_READ", "")
    if path.startswith("actions/variables") and token:
        env["GH_TOKEN"] = token
    cmd = ["gh", "api", f"repos/{REPO}/{path}"]
    if delete:
        cmd += ["--method", "DELETE"]
    result = subprocess.check_output(cmd, env=env, timeout=60, stderr=subprocess.DEVNULL)
    if not delete:
        return json.loads(result)


def pages(path, key=None):
    rows = []
    seen = set()
    total = None
    for page in range(1, 101):
        response = api(f"{path}?per_page=100&page={page}")
        batch = response[key] if key else response
        if key:
            if total is None:
                total = response["total_count"]
            if total != response["total_count"]:
                raise ValueError("inventory changed")
        for row in batch:
            identity = row["name"] if key == "variables" else row["id"]
            if identity in seen:
                raise ValueError("unstable pagination")
            seen.add(identity)
            rows.append(row)
        if len(batch) < 100:
            if key and len(rows) != total:
                raise ValueError("incomplete inventory")
            return rows
    raise ValueError("pagination limit")


def git(*args):
    return subprocess.check_output(["git", *args], text=True, stderr=subprocess.DEVNULL)


def references():
    refs = [git("rev-parse", "HEAD").strip()]
    if api("git/ref/heads/main")["object"]["sha"] != refs[0]:
        raise RuntimeError("main changed, rerun from current main")
    branches = set()
    text = []
    for pr in pages("pulls"):
        n = pr["number"]
        branches.add(pr["head"]["ref"])
        refs.append(pr["head"]["sha"])
        text.append(json.dumps(pr))
        for path in [f"issues/{n}/comments", f"pulls/{n}/comments", f"pulls/{n}/reviews"]:
            text.extend(json.dumps(x) for x in pages(path))
    for ref in set(refs):
        # Read blobs only. Never run PR code or checkout untrusted branches.
        text.append(git("grep", "-I", "-h", ".", ref, "--", ".github", "scripts", "docs"))
    complete = True
    try:
        text.extend(v["value"] for v in pages("actions/variables", "variables"))
    except subprocess.SubprocessError:
        complete = False
    return branches, refs[1:], "\n".join(text), complete


def version(sha):
    path = "apps/client/src-tauri/tauri.conf.json"
    try:
        return json.loads(git("show", sha + ":" + path))["version"]
    except subprocess.SubprocessError:
        import base64
        source = api(f"contents/{path}?ref={sha}")
        return json.loads(base64.b64decode(source["content"]))["version"]


def classify(artifacts, runs, versions, dependencies, now):
    branches, heads, text, complete = dependencies
    newest = {}
    rows = []
    for a in sorted(artifacts, key=lambda x: x["created_at"], reverse=True):
        link = a["workflow_run"]
        rid = link["id"]
        r = runs[rid]
        sha, branch = link["head_sha"], link["head_branch"]
        name = a["name"]
        v = versions.get(sha)
        reason = "unknown"
        replacement = None
        if rid in PINS or a["id"] in BASELINES:
            reason = "migration baseline"
        elif name.startswith(("official-", "verified-")) or r["path"].endswith("/release.yml"):
            reason = "signed release or supporting material"
        elif branch in branches or sha in heads or branch == "feature/v0.3.2-windows-tun-reliability":
            reason = "open PR or PR 27"
        elif str(a["id"]) in text or str(rid) in text or sha in text:
            reason = "referenced ID or commit"
        elif r["status"] != "completed" or r["conclusion"] != "success":
            reason = "unfinished or investigation"
        elif a["expired"] or not a.get("digest") or not v or (r["head_sha"], r["head_branch"]) != (sha, branch):
            reason = "expired or uncertain provenance"
        elif r["path"] == ".github/workflows/libbox.yml":
            reason = "engine test, source or reuse"
        elif name in DEBUG and r["event"] == "pull_request":
            reason = "PR debug"
        elif name in DEBUG and r["path"] == ".github/workflows/foundation.yml" and r["event"] == "push":
            key = (branch, v, name)
            newer = newest.setdefault(key, a)
            if newer["created_at"] <= a["created_at"] or newer["workflow_run"]["id"] == rid:
                reason = "latest successful debug"
            elif dt.datetime.fromisoformat(a["created_at"].replace("Z", "+00:00")) > now - dt.timedelta(days=3):
                reason = "recent debug"
            else:
                replacement = newer["id"]
                reason = f"superseded debug by {replacement}"
        purpose = ("debug installer" if name in DEBUG else
                   "signed packages or distribution materials" if r["path"].endswith("/release.yml") else
                   "engine testing and reuse" if r["path"].endswith("/libbox.yml") else "unknown")
        rows.append(dict(purpose=purpose, id=a["id"], name=name, bytes=a["size_in_bytes"], created=a["created_at"],
                         expires=a["expires_at"], run=rid, workflow=r["path"], status=r["status"],
                         conclusion=r["conclusion"], branch=branch, commit=sha, version=v,
                         digest=a.get("digest"), reason=reason, replacement=replacement,
                         eligible=bool(replacement and complete)))
    return rows


def inventory():
    artifacts = pages("actions/artifacts", "artifacts")
    runs = {r["id"]: r for r in pages("actions/runs", "workflow_runs")}
    versions = {}
    for a in artifacts:
        link = a["workflow_run"]
        if link["id"] not in runs:
            runs[link["id"]] = api(f'actions/runs/{link["id"]}')
        sha = link["head_sha"]
        if sha not in versions:
            try:
                versions[sha] = version(sha)
            except (subprocess.SubprocessError, ValueError, KeyError):
                versions[sha] = None
    deps = references()
    return classify(artifacts, runs, versions, deps, dt.datetime.now(dt.timezone.utc)), deps[3]


def apply(rows, approved):
    deleted = []
    for row in rows:
        ident = row["id"]
        if not row["eligible"] or ident not in approved:
            continue
        fresh, complete = inventory()
        current = {x["id"]: x for x in fresh}
        if not complete or current.get(ident) != row:
            raise RuntimeError("dependency change")
        for item in [current[row["replacement"]], row]:
            live = api(f'actions/artifacts/{item["id"]}')
            run = api(f'actions/runs/{item["run"]}')
            if (live["expired"] or live["digest"] != item["digest"] or
                    live["workflow_run"]["id"] != item["run"] or run["status"] != "completed"
                    or run["conclusion"] != "success"):
                raise RuntimeError("artifact or run changed")
        api(f"actions/artifacts/{ident}", delete=True)
        deleted.append(ident)
        print("Deleted", ident, flush=True)
        if len(deleted) == LIMIT:
            break
    return deleted


def approval():
    import re
    owner = REPO.split("/")[0]
    if os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch":
        if not os.environ["CONFIRMATION"]:
            return ""
        if (os.environ["GITHUB_ACTOR"] != owner or os.environ["GITHUB_TRIGGERING_ACTOR"] != owner
                or os.environ["CONFIRMATION"] not in ("DELETE", "DELETE AND SCHEDULE")):
            raise ValueError("owner confirmation required")
        history = api("actions/workflows/cleanup-artifacts.yml/runs?branch=main&event=workflow_dispatch&status=success&per_page=20")
        if not any(run["head_sha"] == os.environ["GITHUB_SHA"] and
                   run["display_title"].strip() == "Cleanup Dry Run" and
                   run["actor"]["login"] == owner for run in history["workflow_runs"]):
            raise ValueError("run and review an owner Dry Run on this main commit first")
        ids = os.environ["IDS"]
    elif os.environ["GITHUB_EVENT_NAME"] == "schedule":
        runs = api("actions/workflows/cleanup-artifacts.yml/runs?branch=main&event=workflow_dispatch&per_page=1")["workflow_runs"]
        if not runs:
            return ""
        run = runs[0]
        prefix = "Cleanup DELETE AND SCHEDULE "
        if (run["conclusion"] != "success" or run["actor"]["login"] != owner
                or run["triggering_actor"]["login"] != owner or not run["display_title"].startswith(prefix)
                or run["head_sha"] != os.environ["GITHUB_SHA"]):
            return ""
        ids = run["display_title"][len(prefix):]
    else:
        return ""
    if not re.fullmatch(r"[1-9][0-9]{0,19}(,[1-9][0-9]{0,19}){0,9}", ids):
        raise ValueError("expected up to ten reviewed IDs")
    return ids


def main():
    if sys.argv[1:] == ["--approval"]:
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print("ids=" + approval(), file=output)
        return
    rows, complete = inventory()
    Path("inventory.json").write_text(json.dumps(rows, indent=2))
    print("Artifacts", len(rows), "bytes", sum(x["bytes"] for x in rows))
    print("Dependency check complete", complete)
    for row in rows:
        if row["replacement"]:
            print("Candidate" if row["eligible"] else "Blocked", row["id"], row["reason"])
    if sys.argv[1:] == ["--apply"]:
        if not os.environ.get("GITHUB_ACTIONS") or os.environ.get("GITHUB_REF") != "refs/heads/main":
            raise RuntimeError("apply only from the main workflow")
        if not complete:
            raise RuntimeError("repository variables unavailable")
        apply(rows, {int(x) for x in os.environ["APPROVED_IDS"].split(",")})


if __name__ == "__main__":
    main()
