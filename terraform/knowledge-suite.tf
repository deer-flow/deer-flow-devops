resource "github_repository" "knowledge_suite" {
  name                   = "deerflow-extension-knowledge-suite"
  description            = "WeKnora Knowledge Suite for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "knowledge_suite" {
  name        = "extension-knowledge-suite"
  description = "Maintainers of the WeKnora Knowledge Suite extension"
  privacy     = "closed"
}

resource "github_team_membership" "knowledge_suite" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.knowledge_suite.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "knowledge_suite" {
  team_id    = github_team.knowledge_suite.id
  repository = github_repository.knowledge_suite.name
  permission = "maintain"
}

resource "github_repository_collaborator" "knowledge_suite_rangeegnar" {
  repository = github_repository.knowledge_suite.name
  username   = "rangeegnar"
  permission = "maintain"
}

resource "github_repository_ruleset" "knowledge_suite_main" {
  name        = "main"
  repository  = github_repository.knowledge_suite.name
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

resource "github_repository_ruleset" "knowledge_suite_release_tags" {
  name        = "Release tags"
  repository  = github_repository.knowledge_suite.name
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
