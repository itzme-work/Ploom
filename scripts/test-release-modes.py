"""Regression checks for the publication boundary, without a publication token."""
from pathlib import Path
import yaml

flow = yaml.safe_load(Path(__file__).resolve().parents[1].joinpath(".github/workflows/release.yml").read_text())
dispatch = flow[True]["workflow_dispatch"]
inputs = dispatch["inputs"]
assert inputs["mode"]["default"] == "Build only" and inputs["confirm"]["default"] is False
jobs = flow["jobs"]
guard = jobs["publish"]["if"]
assert "inputs.mode == 'Publish' && inputs.confirm && github.event_name == 'workflow_dispatch'" in guard
assert jobs["publish"]["needs"] == ["verify", "signed-connection"]
assert "needs.signed-connection.result == 'success'" in guard
assert jobs["signed-connection"]["needs"] == "verify"
assert jobs["verify"]["needs"] == "build"
assert jobs["build"]["environment"] == "ploom-release"
assert jobs["build"]["strategy"]["matrix"]["version"] == jobs["verify"]["strategy"]["matrix"]["version"]
assert "(inputs.mode == 'Publish' && inputs.confirm)" in jobs["build"]["if"]
assert jobs["windows"]["needs"] == "verify"
assert flow["permissions"] == {"contents": "read"}
for name, job in jobs.items():
    if name == "publish":
        assert job["permissions"] == {"contents":"write"}
    else:
        assert job.get("permissions", flow["permissions"]) == {"contents":"read"}
        assert "gh release " not in str(job.get("steps", []))
assert "|| 'verified-release'" in jobs["verify"]["steps"][-1]["with"]["name"]
print("Build only and Build hotfix pair are read-only. Publish requires confirmation.")
for job in ("build", "signed-connection"):
    assert """inputs.mode == 'Repair Android 0.3.0' && '["ubuntu-latest"]'""" in jobs[job]["strategy"]["matrix"]["os"]
assert "inputs.mode == 'Repair Android 0.3.0' && inputs.version == '0.3.0'" in jobs["build"]["if"]

uploads = [step["with"] for step in jobs["build"]["steps"] if step.get("uses","").startswith("actions/upload-artifact@")]
assert len(uploads)==2
assert set(uploads[0]["path"].splitlines()) == {"apps/client/deliver/*.apk","apps/client/deliver/*.exe"}
assert "*.tar.gz" in uploads[1]["path"] and "*.sig" in uploads[1]["path"]
assert "github.ref_name == github.event.repository.default_branch" in jobs["build"]["if"]
assert "github.actor == github.repository_owner" in jobs["build"]["if"]
