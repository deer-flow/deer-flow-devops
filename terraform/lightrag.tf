resource "github_repository" "lightrag" {
  name                   = "deerflow-extension-lightrag"
  description            = "Read-only LightRAG document and entity relation provider for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "lightrag" {
  name        = "extension-lightrag"
  description = "Maintainers of the lightrag extension"
  privacy     = "closed"
}

resource "github_team_membership" "lightrag" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.lightrag.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "lightrag" {
  team_id    = github_team.lightrag.id
  repository = github_repository.lightrag.name
  permission = "maintain"
}

resource "github_repository_ruleset" "lightrag_main" {
  name        = "main"
  repository  = github_repository.lightrag.name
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

resource "github_repository_ruleset" "lightrag_release_tags" {
  name        = "Release tags"
  repository  = github_repository.lightrag.name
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
