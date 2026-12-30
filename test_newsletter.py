import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import post_to_groupme as publisher
import update_newsletter as updater

class NewsletterTests(unittest.TestCase):
    def setUp(self):
        self.edition = json.loads(Path("tools.json").read_text(encoding="utf-8"))

    def test_current_json_is_used(self):
        edition = publisher.load_edition("tools.json", dt.date.fromisoformat(self.edition["updatedAt"]))
        messages = publisher.build_messages(edition["tools"], "https://example.com")
        self.assertEqual(len(messages), 2)
        self.assertIn(edition["tools"][0]["name"], messages[1])
        self.assertLessEqual(len(messages[1]), 1000)
        self.assertNotIn("Cohere Transcription & Nano", messages[1])

    def test_stale_json_rejected(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            publisher.load_edition("tools.json", dt.date.fromisoformat(self.edition["updatedAt"]) + dt.timedelta(days=1))

    def test_missing_feeds_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tools.json"
            path.write_text("old content", encoding="utf-8")
            with patch.dict("os.environ", {"GEMINI_API_KEY": "fake", "DATA_PATH": str(path)}):
                with patch.object(updater, "fetch_recent_items", return_value=[]):
                    self.assertEqual(updater.main(), 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "old content")

    def test_no_post_on_stale_edition(self):
        with patch.dict("os.environ", {"GROUPME_BOT_ID": "fake"}):
            with patch.object(publisher, "load_edition", side_effect=ValueError("stale")):
                with patch.object(publisher, "post_message") as send:
                    self.assertEqual(publisher.main(), 1)
                    send.assert_not_called()

if __name__ == "__main__":
    unittest.main()
