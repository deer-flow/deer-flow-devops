import json
import unittest
from unittest.mock import patch

from scripts import poll_upstream_proposals as poll


class PollTests(unittest.TestCase):
    @patch("scripts.provision_extension.api")
    def test_review_withdrawn(self, api):
        from scripts.provision_extension import proposal
        api.return_value = '{"state":"open","labels":[]}'
        self.assertIsNone(proposal("42", require_review=True))

    @patch("scripts.provision_extension.api")
    def test_classification_label_is_not_review_approval(self, api):
        from scripts.provision_extension import proposal
        api.return_value = json.dumps({
            "state": "open", "labels": [{"name": "extension"}],
            "user": {"login": "alice"},
            "body": "### Extension name\ndemo\n### Repository hosting\n" + poll.HOSTING_REQUEST,
        })
        self.assertIsNone(proposal("42", require_review=True))

    @patch.object(poll, "already_declared", side_effect=lambda n: n == "49")
    @patch.object(poll, "api")
    def test_pages_and_hosting(self, api, declared):
        issue = {
            "title": "[Extension] demo", "state": "open", "labels": [{"name": "extension:provision-approved"}], "number": 42,
            "body": "### Repository hosting\r\n" + poll.HOSTING_REQUEST,
        }
        page = [
            issue,
            dict(issue, number=43, title="demo", labels=[{"name": "extension"}, {"name": "extension:provision-approved"}]),
            dict(issue, number=44, labels=[]),
            dict(issue, number=45, pull_request={}),
            dict(issue, number=46, body="### Repository hosting\nI will host it independently"),
            dict(issue, number=47, body=None),
            dict(issue, number=48, state="closed"),
            dict(issue, number=49),
            dict(issue, number=50, labels=[{"name": "extension"}]),
            dict(issue, number=51, labels=[{"name": "extension:provision-approved-other"}]),
        ]
        api.side_effect = [json.dumps([issue] * 100), json.dumps(page)]
        self.assertEqual(poll.candidates(), ["42", "43"])
        self.assertNotIn("since=", api.call_args.args[0])
        self.assertIn("state=open&labels=extension:provision-approved", api.call_args.args[0])
        self.assertIn("page=2", api.call_args.args[0])

    @patch.object(poll, "api", return_value="[]")
    def test_no_matches(self, api):
        self.assertEqual(poll.candidates(), [])
