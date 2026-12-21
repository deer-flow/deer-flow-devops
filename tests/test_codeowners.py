import unittest

from scripts.codeowners import owners


class CodeOwnersTests(unittest.TestCase):
    def test_prefix_individual_owners(self):
        declaration = """
        resource "github_team" "demo" {
          name = "extension-demo"
        }
        resource "github_team_membership" "demo" {
          for_each = toset(["alice", "bob"])
        }
        resource "github_repository_collaborator" "demo" {
          username = "outside-user"
        }
        """
        self.assertEqual(
            owners("demo", declaration),
            ["@deer-flow/extension-demo", "@alice", "@bob", "@outside-user"],
        )
