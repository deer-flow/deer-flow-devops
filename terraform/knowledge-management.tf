resource "github_repository" "knowledge_management" {
  name                   = "deerflow-extension-knowledge-management"
  description            = "Optional provider-owned knowledge ingestion and processing for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "knowledge_management" {
  name        = "extension-knowledge-management"
  description = "Maintainers of the knowledge-management extension"
  privacy     = "closed"
}

resource "github_team_membership" "knowledge_management" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.knowledge_management.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "knowledge_management" {
  team_id    = github_team.knowledge_management.id
  repository = github_repository.knowledge_management.name
  permission = "maintain"
}

resource "github_repository_ruleset" "knowledge_management_main" {
  name        = "main"
  repository  = github_repository.knowledge_management.name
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

resource "github_repository_ruleset" "knowledge_management_release_tags" {
  name        = "Release tags"
  repository  = github_repository.knowledge_management.name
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
