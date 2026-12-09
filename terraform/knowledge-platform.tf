resource "github_repository" "knowledge_platform" {
  name                   = "deerflow-extension-knowledge-platform"
  description            = "Optional platform connection and hierarchical knowledge-space policy"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "knowledge_platform" {
  name        = "extension-knowledge-platform"
  description = "Maintainers of the knowledge-platform extension"
  privacy     = "closed"
}

resource "github_team_membership" "knowledge_platform" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.knowledge_platform.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "knowledge_platform" {
  team_id    = github_team.knowledge_platform.id
  repository = github_repository.knowledge_platform.name
  permission = "maintain"
}

resource "github_repository_ruleset" "knowledge_platform_main" {
  name        = "main"
  repository  = github_repository.knowledge_platform.name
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

resource "github_repository_ruleset" "knowledge_platform_release_tags" {
  name        = "Release tags"
  repository  = github_repository.knowledge_platform.name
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
