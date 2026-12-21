import contextlib
import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts import provision_extension as provision


class DraftTests(unittest.TestCase):
    def preview(self, hosting="Yes, I would like a repository under deer-flow",
                prototype="", records=None):
        issue = {
            "user": {"login": "alice"},
            "body": (
                "### Extension name\r\ndeerflow-extension-demo\r\n"
                f"### Repository hosting\r\n{hosting}\r\n"
                "### Description and use case\r\n" + "x" * 400 +
                f"\r\n### Existing repository or prototype\r\n{prototype}"
            ),
        }
        responses = [issue, records or [], {"tag_name": "v2.2.0"}, {"sha": "a" * 40}]
        args = SimpleNamespace(
            issue="123456789", require_review=False, draft=True, dry_run=True, force=False,
            maintainer=None, collaborator=[], host_ref=None, id=None,
            description=None, source_ref=None, source_path=None, template=None,
            copyright_holder=None, copyright_year=None, license=None,
        )
        output = io.StringIO()
        with patch.object(provision, "api", side_effect=map(json.dumps, responses)):
            with contextlib.redirect_stdout(output):
                provision.run(args)
        return output.getvalue()

    def test_only_explicit_hosting(self):
        for answer in ("", "Not under deer-flow", "Discuss first"):
            self.assertIn("Skipping", self.preview(answer))

    def test_existing_reference(self):
        record = {"number": 7, "body": "https://github.com/bytedance/deer-flow/issues/123456789"}
        self.assertIn("already referenced by #7", self.preview(records=[record]))

    def test_starter(self):
        result = self.preview()
        self.assertIn('"template": "python"', result)
        self.assertIn("x" * 349 + "…", result)
        self.assertIn("proposal-123456789-demo", result)

    def test_import(self):
        result = self.preview(prototype="https://github.com/alice/example")
        self.assertIn('"repository": "alice/example"', result)
        self.assertIn("a" * 40, result)
