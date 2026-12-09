resource "github_repository" "workspace_search" {
  name                   = "deerflow-extension-workspace-search"
  description            = "Visible conversation full-text search for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "workspace_search" {
  name        = "extension-workspace-search"
  description = "Maintainers of the workspace-search extension"
  privacy     = "closed"
}

resource "github_team_membership" "workspace_search" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.workspace_search.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "workspace_search" {
  team_id    = github_team.workspace_search.id
  repository = github_repository.workspace_search.name
  permission = "maintain"
}

resource "github_repository_ruleset" "workspace_search_main" {
  name        = "main"
  repository  = github_repository.workspace_search.name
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

resource "github_repository_ruleset" "workspace_search_release_tags" {
  name        = "Release tags"
  repository  = github_repository.workspace_search.name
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
