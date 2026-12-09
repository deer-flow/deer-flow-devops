resource "github_repository" "knowledge" {
  name                   = "deerflow-extension-knowledge"
  description            = "Offline synthetic read-only knowledge provider for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "knowledge" {
  name        = "extension-knowledge"
  description = "Maintainers of the knowledge extension"
  privacy     = "closed"
}

resource "github_team_membership" "knowledge" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.knowledge.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "knowledge" {
  team_id    = github_team.knowledge.id
  repository = github_repository.knowledge.name
  permission = "maintain"
}

resource "github_repository_ruleset" "knowledge_main" {
  name        = "main"
  repository  = github_repository.knowledge.name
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

resource "github_repository_ruleset" "knowledge_release_tags" {
  name        = "Release tags"
  repository  = github_repository.knowledge.name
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
