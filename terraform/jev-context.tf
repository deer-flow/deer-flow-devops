resource "github_repository" "jev_context" {
  name                   = "deerflow-extension-jev-context"
  description            = "Opt-in Jev pruning of old read-only tool results for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "jev_context" {
  name        = "extension-jev-context"
  description = "Maintainers of the jev-context extension"
  privacy     = "closed"
}

resource "github_team_membership" "jev_context" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.jev_context.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "jev_context" {
  team_id    = github_team.jev_context.id
  repository = github_repository.jev_context.name
  permission = "maintain"
}

resource "github_repository_ruleset" "jev_context_main" {
  name        = "main"
  repository  = github_repository.jev_context.name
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

resource "github_repository_ruleset" "jev_context_release_tags" {
  name        = "Release tags"
  repository  = github_repository.jev_context.name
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
