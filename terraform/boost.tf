# Proposal: https://github.com/bytedance/deer-flow/issues/9672
resource "github_repository" "boost" {
  name                   = "deerflow-extension-boost"
  description            = "Structured 5-phase Boost governance extension for DeerFlow 2.x with fail-closed write guardrails, independent multi-perspective critic reviews, and strict verification gates."
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "boost" {
  name        = "extension-boost"
  description = "Maintainers of the boost extension"
  privacy     = "closed"
}

resource "github_team_membership" "boost" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.boost.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "boost" {
  team_id    = github_team.boost.id
  repository = github_repository.boost.name
  permission = "maintain"
}

resource "github_repository_collaborator" "boost" {
  for_each   = toset(["jiuyueq"])
  repository = github_repository.boost.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "boost_main" {
  name        = "main"
  repository  = github_repository.boost.name
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["refs/heads/main"]
      exclude = []
    }
  }

  rules {
    non_fast_forward = true
    pull_request {}

    required_status_checks {
      required_check {
        context        = "compatible-release / integration"
        integration_id = 15368
      }
    }
  }
}

resource "github_repository_ruleset" "boost_release_tags" {
  name        = "Release tags"
  repository  = github_repository.boost.name
  target      = "tag"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["refs/tags/v*"]
      exclude = []
    }
  }

  rules {
    deletion = true
    update   = true
  }
}
