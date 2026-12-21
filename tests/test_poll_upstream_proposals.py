import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from scripts import poll_upstream_proposals as poll


class PollTests(unittest.TestCase):
    now = datetime(2026, 12, 21, 12, 17, tzinfo=timezone.utc)

    @patch.object(poll, "api")
    def test_first_poll(self, api):
        api.return_value = '{"workflow_runs":[]}'
        self.assertEqual(poll.window_start(self.now), self.now - timedelta(hours=2))

    @patch.object(poll, "api")
    def test_delayed_poll(self, api):
        api.return_value = '{"workflow_runs":[{"created_at":"2026-12-21T07:17:00Z"}]}'
        self.assertEqual(poll.window_start(self.now), self.now.replace(hour=7, minute=12))
        self.assertIn("event=schedule&status=success", api.call_args.args[0])

    @patch.object(poll, "api")
    def test_pages_and_hosting(self, api):
        issue = {
            "title": "[Extension] demo", "labels": [], "number": 42,
            "body": "### Repository hosting\r\n" + poll.HOSTING_REQUEST,
        }
        page = [
            issue,
            dict(issue, number=43, title="demo", labels=[{"name": "extension"}]),
            dict(issue, number=44, title="unrelated"),
            dict(issue, number=45, pull_request={}),
            dict(issue, number=46, body="### Repository hosting\nI will host it independently"),
            dict(issue, number=47, body=None),
        ]
        api.side_effect = [json.dumps([issue] * 100), json.dumps(page)]
        self.assertEqual(poll.candidates(self.now), ["42", "43"])
        self.assertIn("since=2026-12-21T12%3A17%3A00Z", api.call_args.args[0])
        self.assertIn("page=2", api.call_args.args[0])

    @patch.object(poll, "api", return_value="[]")
    def test_no_matches(self, api):
        self.assertEqual(poll.candidates(self.now), [])
