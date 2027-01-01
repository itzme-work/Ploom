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
                        expires_at="2030-04-02", digest="sha256:fixture")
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

    def test_recheck_and_limit(self):
        rows = self.rows(6)
        deleted = []
        def api(path, delete=False):
            if delete:
                deleted.append(path)
            elif "/runs/" in path:
                return self.run
            else:
                return dict(self.art, workflow_run={"id":int(path.split("/")[-1])-900})
        with patch.dict(m, inventory=lambda: (rows, True), api=api):
            self.run["status"] = "in_progress"
            with self.assertRaises(RuntimeError):
                m["apply"](rows, {1001})
            self.assertFalse(deleted)
            self.run["status"] = "completed"
            m["apply"](rows, set(range(1001, 1007)))
            self.assertEqual(len(deleted), 3)

    def test_owner(self):
        with patch.dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch", CONFIRMATION="",
                        GITHUB_ACTOR="other", GITHUB_TRIGGERING_ACTOR="itzme-work", IDS="1001"):
            self.assertEqual(m["approval"](), "")
            os.environ["CONFIRMATION"] = "DELETE"
            with self.assertRaises(ValueError):
                m["approval"]()
            os.environ["GITHUB_ACTOR"] = "itzme-work"
            os.environ["GITHUB_SHA"] = "new"
            history = []
            with patch.dict(m, api=lambda _: dict(workflow_runs=history)):
                with self.assertRaises(ValueError):
                    m["approval"]()
                history.append(dict(head_sha="new", display_title="Cleanup Dry Run", actor=dict(login="itzme-work")))
                self.assertEqual(m["approval"](), "1001")
            os.environ.update(GITHUB_EVENT_NAME="schedule", GITHUB_SHA="new")
            user = dict(login="itzme-work")
            run = dict(actor=user, triggering_actor=user, conclusion="success",
                       head_sha="old", display_title="Cleanup DELETE AND SCHEDULE 1001")
            with patch.dict(m, api=lambda _: dict(workflow_runs=[run])):
                self.assertEqual(m["approval"](), "")
                run["head_sha"] = "new"
                self.assertEqual(m["approval"](), "1001")


if __name__ == "__main__":
    unittest.main()
