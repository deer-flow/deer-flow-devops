import contextlib
import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts import provision_extension as provision


class DraftTests(unittest.TestCase):
    def preview(self, hosting="Yes, I would like a repository under deer-flow",
                prototype="", records=None, description=None,
                draft=True, override=None, require_review=False, labels=(), state="open"):
        issue = {
            "state": state,
            "labels": [{"name": label} for label in labels],
            "user": {"login": "alice"},
            "body": (
                "### Extension name\r\ndeerflow-extension-demo\r\n"
                f"### Repository hosting\r\n{hosting}\r\n"
                + (f"### Repository description\r\n{description}\r\n"
                   if description is not None else "") +
                "### Description and use case\r\n" + "x" * 400 +
                f"\r\n### Existing repository or prototype\r\n{prototype}"
            ),
        }
        responses = [issue, records or [], {"tag_name": "v2.2.0"}, {"sha": "a" * 40}]
        args = SimpleNamespace(
            issue="123456789", require_review=require_review, draft=draft, dry_run=True, force=False,
            maintainer=None if draft else ["alice"], collaborator=[],
            host_ref=None if draft else "v2.2.0", id=None,
            description=override, source_ref=None, source_path=None,
            template=None if draft else "python",
            copyright_holder=None if draft else "alice",
            copyright_year=None, license=None if draft else "MIT",
        )
        output = io.StringIO()
        with patch.object(provision, "api", side_effect=map(json.dumps, responses)):
            with contextlib.redirect_stdout(output):
                provision.run(args)
        return output.getvalue()

    def test_only_explicit_hosting(self):
        for answer in ("", "Not under deer-flow", "Discuss first"):
            self.assertIn("Skipping", self.preview(answer))

    def test_auto_draft_requires_provision_approval(self):
        for labels in ((), ("extension",), ("extension:provision-approved-other",)):
            with self.subTest(labels=labels):
                self.assertIn("Skipping", self.preview(require_review=True, labels=labels))
        for labels in (("extension:provision-approved",),
                       ("extension", "extension:provision-approved")):
            with self.subTest(labels=labels):
                self.assertIn("proposal-123456789-demo", self.preview(require_review=True, labels=labels))

    def test_auto_draft_still_requires_open_issue_and_hosting(self):
        labels = ("extension:provision-approved",)
        self.assertIn("Skipping", self.preview(require_review=True, labels=labels, state="closed"))
        self.assertIn("Skipping", self.preview(require_review=True, labels=labels, hosting="Discuss first"))

    def test_manual_draft_can_bypass_auto_approval(self):
        self.assertIn("proposal-123456789-demo", self.preview(labels=("extension",)))

    def test_existing_reference(self):
        record = {"number": 7, "body": "https://github.com/bytedance/deer-flow/issues/123456789"}
        self.assertIn("already referenced by #7", self.preview(records=[record]))

    def test_starter(self):
        result = self.preview()
        self.assertIn('"template": "python"', result)
        self.assertIn("x" * 349 + "…", result)
        self.assertIn("proposal-123456789-demo", result)

    def test_new_repository_required_ci_context(self):
        for result in (self.preview(), self.preview(prototype="https://github.com/alice/example")):
            self.assertIn('context        = "extension-required"', result)
            self.assertIn('integration_id = 15368', result)
            self.assertNotIn('context        = "compatible-release / integration"', result)

    def test_import(self):
        result = self.preview(prototype="https://github.com/alice/example")
        self.assertIn('"repository": "alice/example"', result)
        self.assertIn("a" * 40, result)

    def test_repository_description_takes_precedence(self):
        result = self.preview(description="A short repository description")
        self.assertIn('"A short repository description"', result)
        self.assertNotIn("x" * 349, result)

    def test_repository_description_accepts_350_characters(self):
        description = "a" * 350
        self.assertIn('"' + description + '"', self.preview(description=description))

    def test_repository_description_rejects_invalid_values(self):
        for description in ("", "  ", "_No response_", "a" * 351, "first\nsecond", "test\x00"):
            with self.subTest(description=repr(description)):
                with self.assertRaisesRegex(ValueError, "Repository description"):
                    self.preview(description=description)

    def test_manual_proposal_uses_repository_description(self):
        result = self.preview(description="Short description", draft=False)
        self.assertIn('"Short description"', result)

    def test_manual_description_override(self):
        result = self.preview(description="a" * 351, draft=False, override="Approved override")
        self.assertIn('"Approved override"', result)
