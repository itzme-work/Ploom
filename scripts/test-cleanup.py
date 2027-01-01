import datetime as dt
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

m = runpy.run_path(str(Path(__file__).with_name("cleanup-artifacts.py")))["main"].__globals__


class Safety(unittest.TestCase):
    def setUp(self):
        self.run = dict(status="completed", conclusion="success", event="push",
                        path=".github/workflows/foundation.yml", head_branch="main", head_sha="abcdef")
        self.art = dict(name="ploom-android-arm64-debug", size_in_bytes=100, expired=False,
                        expires_at="2099-04-02T00:00:00Z", digest="sha256:"+"a"*64)
        self.deps = (set(), [], "", True)

    def rows(self, count=2):
        items = []
        for n in range(1, count+1):
            link = dict(id=100+n, head_branch="main", head_sha="abcdef")
            items.append(dict(self.art, id=1000+n, workflow_run=link, created_at=f"2026-01-{n:02}T00:00:00Z"))
        return m["classify"](items, {101+n: self.run for n in range(count)}, {"abcdef":"0.3.1"},
                             self.deps, dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc))

    def test_protected(self):
        self.assertTrue(self.rows()[-1]["eligible"])
        for deps in [({"main"}, [], "", True), (set(), [], "101", True),
                     (set(), [], "1001", True), (set(), [], "", False)]:
            self.deps = deps
            self.assertFalse(any(x["eligible"] for x in self.rows()))
        self.deps = (set(), [], "", True)
        with patch.dict(m, PINS={101}):
            self.assertFalse(self.rows()[-1]["eligible"])
        for name in ["official-Windows", "official-Linux", "verified-release", "unknown", "emulator-apk"]:
            self.art["name"] = name
            self.assertFalse(any(x["eligible"] for x in self.rows()))

    def test_active(self):
        for status in ["queued", "waiting", "in_progress"]:
            self.run["status"] = status
            self.assertFalse(any(x["eligible"] for x in self.rows()))

    def test_pages(self):
        response = [{"id":n} for n in range(101)]
        with patch.dict(m, api=Mock(side_effect=[dict(total_count=101, artifacts=page)
                                                 for page in [response[:100], response[100:]]])):
            self.assertEqual(m["pages"]("actions/artifacts", "artifacts"), response)
        with patch.dict(m, api=Mock(side_effect=TimeoutError)):
            with self.assertRaises(TimeoutError):
                m["pages"]("actions/artifacts")

    def test_dry(self):
        api = Mock()
        with patch.dict(m, api=api, inventory=lambda: (self.rows(), True)), patch.object(Path, "write_text"), patch("sys.argv", ["script"]):
            m["main"]()
        api.assert_not_called()

    def test_alternate_replacement(self):
        items = []
        for i, (rid, expiry) in enumerate([(101, 5), (102, 7), (101, 4)], 1):
            link = dict(id=rid, head_branch="main", head_sha="abcdef")
            items.append(dict(self.art, id=1000+i, workflow_run=link,
                              expires_at=f"2026-02-0{expiry}T00:00:00Z", created_at=f"2026-01-0{i}T00:00:00Z"))
        rows = m["classify"](items, {101:self.run,102:self.run}, {"abcdef":"0.3.1"},
                             self.deps, dt.datetime(2026,2,1,tzinfo=dt.timezone.utc))
        self.assertEqual(rows[-1]["replacement"], 1002)
        self.assertFalse(rows[1]["eligible"])

    def test_workflow_gate(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/cleanup-artifacts.yml"
        import yaml
        gate = yaml.safe_load(workflow.read_text())["jobs"]["delete"]["if"]
        for field in ["inputs.ids != ''", "inputs.report_run != ''", "github.event_name == 'workflow_dispatch'"]:
            self.assertIn(field, gate)

    def test_numeric_boundaries(self):
        self.deps = (set(), [], "210012 31018", True)
        self.assertTrue(self.rows()[-1]["eligible"])

    def test_variables_denied(self):
        import subprocess
        for denied in ("actions/variables", "environments", "environments/test/variables"):
            def pages(path, key):
                if path == denied:
                    raise subprocess.CalledProcessError(1, "gh")
                return [{"name":"test"}] if key == "environments" else []
            with patch.dict(m, pages=pages):
                self.assertFalse(m["variable_references"]([]))

    def test_missing_ref(self):
        import subprocess
        for code in (1, 128):
            with patch.dict(m, pages=lambda *args: [], api=lambda _: {"object":{"sha":"main"}},
                            git=Mock(side_effect=["main", subprocess.CalledProcessError(code, "git")])):
                self.assertEqual(m["references"]()[-1], code == 1)

    def test_owner_only(self):
        env = dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REPOSITORY=m["REPO"],
                   GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="1", IDS="1001",
                   GITHUB_ACTOR="itzme-work", GITHUB_TRIGGERING_ACTOR="itzme-work", CONFIRMATION="DELETE")
        with patch.dict(os.environ, env):
            self.assertEqual(m["approval"](), [1001])
            for key, value in [("GITHUB_EVENT_NAME","schedule"), ("GITHUB_ACTOR","other"),
                               ("GITHUB_TRIGGERING_ACTOR","other"), ("GITHUB_RUN_ATTEMPT","2"),
                               ("CONFIRMATION",""), ("IDS","1,2,3,4"), ("IDS","1,1")]:
                with patch.dict(os.environ, {key:value}), self.assertRaises(ValueError):
                    m["apply"]()

    def test_stale_report(self):
        import json
        run = dict(path=".github/workflows/cleanup-artifacts.yml", event="schedule", head_branch="main",
                   head_repository=dict(full_name=m["REPO"]), conclusion="success", head_sha="commit",
                   display_title="Cleanup Dry Run", run_attempt=1)
        report = dict(run="123", complete=True, created="2020-01-01T00:00:00+00:00", rows=[])
        with patch.dict(os.environ, REPORT_RUN="123", GITHUB_SHA="commit"), patch.dict(m, api=lambda _:run), \
                patch("subprocess.run"), patch.object(Path, "read_text", return_value=json.dumps(report)), \
                self.assertRaises(ValueError):
            m["reviewed"]()

    def test_changed_dependencies_or_ids(self):
        rows = self.rows()
        for ids, snapshot in [([1002], rows), ([1001], [])]:
            api = Mock()
            with patch.dict(m, approval=lambda:ids, reviewed=lambda:m["candidates"](rows),
                            inventory=lambda:(snapshot, True), api=api), self.assertRaises((ValueError, RuntimeError)):
                m["apply"]()
            api.assert_not_called()

    def test_expired_replacement_and_active_run(self):
        row = self.rows()[0]
        for expired,status in [(True,"completed"), (False,"queued")]:
            live = dict(self.art, expired=expired, workflow_run=dict(id=row["run"]))
            with patch.dict(m, api=Mock(side_effect=[live, dict(self.run, status=status)])), self.assertRaises(RuntimeError):
                m["check_live"](row, dt.timedelta(days=1))

    def test_partial_failure(self):
        rows = self.rows(4)
        api = Mock(side_effect=[None, TimeoutError])
        with patch.dict(m, approval=lambda:[1001,1002,1003], reviewed=lambda:m["candidates"](rows),
                        inventory=Mock(side_effect=[(rows,True),(rows[:-1],True)]), check_live=Mock(), api=api), \
                patch("builtins.print"), self.assertRaises(TimeoutError):
            m["apply"]()
        self.assertEqual(api.call_count,2)


if __name__ == "__main__":
    unittest.main()
