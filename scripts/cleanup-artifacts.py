"""Conservative Ploom Actions inventory. No deletes without a reviewed ID and live checks."""
import datetime as dt
import json
import re
from urllib.parse import quote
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


def variable_references(text):
    complete = True
    paths = ["actions/variables"]
    try:
        for environment in pages("environments", "environments"):
            paths.append("environments/" + quote(environment["name"], safe="") + "/variables")
    except subprocess.SubprocessError:
        complete = False
    for path in paths:
        try:
            text.extend(v["value"] for v in pages(path, "variables"))
        except subprocess.SubprocessError:
            complete = False
    return complete


def references():
    refs = [git("rev-parse", "HEAD").strip()]
    main = api("git/ref/heads/main")["object"]["sha"]
    if os.getenv("GITHUB_ACTIONS") and main != refs[0]:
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
    scanned = True
    for ref in set(refs + [main]):
        # Read blobs only. Never run PR code or checkout untrusted branches.
        try:
            text.append(git("grep", "-I", "-h", ".", ref, "--", ".github", "scripts", "docs", "README.md", "AGENTS.md"))
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 1:  # 1 means no matching lines
                scanned = False
    complete = variable_references(text)
    return branches, refs[1:], "\n".join(text), complete and scanned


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
    numbers = set(re.findall(r"[0-9]+", text))
    newest = {}
    exact = {}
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
        elif str(a["id"]) in numbers or str(rid) in numbers or sha in text:
            reason = "referenced ID or commit"
        elif r["status"] != "completed" or r["conclusion"] != "success":
            reason = "unfinished or investigation"
        elif (not a["expired"] and
              dt.datetime.fromisoformat(a["expires_at"].replace("Z", "+00:00")) <= now):
            reason = "expired"
        elif a["expired"] or not re.fullmatch("sha256:[0-9a-f]{64}", a.get("digest") or "") or not v or (r["head_sha"], r["head_branch"]) != (sha, branch):
            reason = "expired or uncertain provenance"
        elif r["path"] == ".github/workflows/libbox.yml":
            reason = "engine test, source or reuse"
        elif name in DEBUG and r["event"] == "pull_request":
            reason = "PR debug"
        elif name in DEBUG and r["path"] == ".github/workflows/foundation.yml" and r["event"] == "push":
            key = (branch, v, name)
            identity = (key, sha, a["digest"], a["size_in_bytes"])
            retained = exact.setdefault(identity, [])
            duplicate = next((copy for copy in retained
                              if copy["workflow_run"]["id"] != rid
                              and copy["expires_at"] >= a["expires_at"]
                              and copy["created_at"] > a["created_at"]), None)
            newer = newest.setdefault(key, a)
            if dt.datetime.fromisoformat(a["created_at"].replace("Z", "+00:00")) > now - dt.timedelta(days=3):
                reason = "recent debug"
            elif duplicate:
                replacement = duplicate["id"]
                reason = f"identical debug archive {replacement}"
            elif newer is a:
                reason = "latest successful debug"
            else:
                reason = "newer build, equivalence unproven"
            # Never use a deletion candidate to protect another candidate.
            if not replacement and dt.datetime.fromisoformat(a["expires_at"].replace("Z", "+00:00")) > now + dt.timedelta(days=1):
                retained.append(a)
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


def candidates(rows):
    return {row["id"]: row for row in rows if row["eligible"]}


def approval():
    env = os.environ
    if (env.get("GITHUB_EVENT_NAME") != "workflow_dispatch" or
            env.get("GITHUB_REF") != "refs/heads/main" or env.get("GITHUB_REPOSITORY") != REPO or
            env.get("GITHUB_RUN_ATTEMPT") != "1" or env.get("CONFIRMATION") != "DELETE" or
            any(env.get(key) != REPO.split("/")[0] for key in ("GITHUB_ACTOR", "GITHUB_TRIGGERING_ACTOR"))):
        raise ValueError("fresh manual owner approval on main required")
    ids = env["IDS"]
    if not re.fullmatch(r"[1-9][0-9]{0,19}(,[1-9][0-9]{0,19}){0,2}", ids):
        raise ValueError("expected one to three IDs")
    requested = list(map(int, ids.split(",")))
    if len(set(requested)) != len(requested):
        raise ValueError("duplicate ID")
    return requested


def reviewed():
    run_id = os.environ["REPORT_RUN"]
    if not re.fullmatch("[1-9][0-9]{0,19}", run_id):
        raise ValueError("missing Dry Run ID")
    run = api(f"actions/runs/{run_id}")
    if (run["path"] != ".github/workflows/cleanup-artifacts.yml" or
            run["event"] not in ("schedule", "workflow_dispatch") or run["head_branch"] != "main"
            or run["head_repository"]["full_name"] != REPO or run["conclusion"] != "success"
            or run["head_sha"] != os.environ["GITHUB_SHA"] or run["display_title"] != "Cleanup Dry Run"
            or run["run_attempt"] != 1):
        raise ValueError("untrusted Dry Run")
    subprocess.run(["gh", "run", "download", run_id, "--repo", REPO, "--name", "cleanup-report",
                    "--dir", "reviewed"], check=True, timeout=90)
    report = json.loads(Path("reviewed/inventory.json").read_text())
    if (str(report["run"]) != run_id or not report["complete"] or
            dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(report["created"]) >= dt.timedelta(hours=24)):
        raise ValueError("stale or incomplete Dry Run")
    return candidates(report["rows"])


def check_live(item, reserve):
    live = api(f'actions/artifacts/{item["id"]}')
    run = api(f'actions/runs/{item["run"]}')
    expires = dt.datetime.fromisoformat(live["expires_at"].replace("Z", "+00:00"))
    if (live["expired"] or expires <= dt.datetime.now(dt.timezone.utc) + reserve or
            live["expires_at"] != item["expires"] or live["digest"] != item["digest"] or
            live["size_in_bytes"] != item["bytes"] or live["name"] != item["name"] or
            live["workflow_run"]["id"] != item["run"] or run["status"] != "completed"
            or run["head_sha"] != item["commit"] or run["conclusion"] != "success"):
        raise RuntimeError("artifact or run changed")


def validated_request():
    ids = approval()
    expected = reviewed()
    if not set(ids) <= expected.keys() or len(ids) > LIMIT:
        raise ValueError("unreviewed ID or limit exceeded")
    return ids, expected


def apply():
    ids, expected = validated_request()
    for ident in ids:
        rows, complete = inventory()
        if not complete or candidates(rows) != expected:
            raise RuntimeError("reviewed candidate set changed")
        row = expected.pop(ident)
        replacement = next(x for x in rows if x["id"] == row["replacement"])
        check_live(replacement, dt.timedelta(days=1))
        check_live(row, dt.timedelta())
        api(f"actions/artifacts/{ident}", delete=True)
        print("Removed", ident, flush=True)


def main():
    if sys.argv[1:] == ["--validate"]:
        validated_request()
        return
    if sys.argv[1:] == ["--apply"]:
        apply()
        return
    rows, complete = inventory()
    report = dict(created=dt.datetime.now(dt.timezone.utc).isoformat(), run=os.getenv("GITHUB_RUN_ID"),
                  complete=complete, rows=rows)
    Path("inventory.json").write_text(json.dumps(report, separators=(",", ":")))
    print("Artifacts", len(rows), "bytes", sum(x["bytes"] for x in rows))
    print("Dependency check complete", complete, "eligible", len(candidates(rows)))


if __name__ == "__main__":
    main()
