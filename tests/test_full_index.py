import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/codex-usage-reports/lib"))

from codex_usage_reports.auto_report import configure, handle  # noqa: E402
from codex_usage_reports.util import stable_hash  # noqa: E402


class FullIndexTest(unittest.TestCase):
    def test_full_index_preserves_active_turns_and_rejects_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            configure(root, enabled=True, threshold_seconds=0)
            payload = {"hook_event_name": "UserPromptSubmit", "session_id": "example-session",
                       "turn_id": "first"}
            self.assertIn("hookSpecificOutput", handle(payload, root, home=root))
            key = stable_hash(["example-session", "first"])
            directory = root / "auto-reports"
            with closing(sqlite3.connect(directory / "timing.sqlite3")) as db:
                db.execute("UPDATE turns SET started=0,state='reported',report=key||'.md'")
                db.executemany(
                    "INSERT INTO turns VALUES (?, 's', 't', ?, 0, '{}', ?, 1, ?)",
                    ((str(i), i, "started" if i == 1 else "reported", f"{i}.md")
                     for i in range(1, 10000)),
                )
                db.execute("CREATE TABLE reconciliations (key TEXT PRIMARY KEY, state TEXT)")
                db.execute("INSERT INTO reconciliations VALUES ('2','running')")
                db.commit()
                new = dict(payload, turn_id="next")
                # A failed pending-file claim must roll back the rotation as well.
                target = directory / (stable_hash(["example-session", "next"]) + ".md")
                target.touch()
                self.assertIn("systemMessage", handle(new, root, home=root))
                self.assertEqual(db.execute("SELECT count(*) FROM turns").fetchone()[0], 10000)
                target.unlink()
                self.assertIn("hookSpecificOutput", handle(new, root, home=root))
                self.assertEqual(db.execute("SELECT count(*) FROM turns").fetchone()[0], 9001)
                self.assertEqual(db.execute(
                    "SELECT count(*) FROM archived_turns").fetchone()[0], 1000)
                self.assertEqual(db.execute(
                    "SELECT count(*) FROM turns WHERE key IN ('1','2')").fetchone()[0], 2)
                self.assertEqual(db.execute(
                    "SELECT report FROM archived_turns WHERE key=?", (key,)
                ).fetchone()[0], key + ".md")
                self.assertIsNone(handle(payload, root, home=root))
                self.assertIn("systemMessage", handle(dict(new, hook_event_name="Stop"),
                                                       root, home=root))
                self.assertTrue(target.with_suffix(".json").is_file())
