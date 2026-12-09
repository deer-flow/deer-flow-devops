resource "github_repository" "jev_screening" {
  name                   = "deerflow-extension-jev-screening"
  description            = "Opt-in advisory screening of fetched content, contributed as a DeerFlow extension middleware"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "jev_screening" {
  name        = "extension-jev-screening"
  description = "Maintainers of the jev-screening extension"
  privacy     = "closed"
}

resource "github_team_membership" "jev_screening" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.jev_screening.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "jev_screening" {
  team_id    = github_team.jev_screening.id
  repository = github_repository.jev_screening.name
  permission = "maintain"
}

resource "github_repository_ruleset" "jev_screening_main" {
  name        = "main"
  repository  = github_repository.jev_screening.name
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

resource "github_repository_ruleset" "jev_screening_release_tags" {
  name        = "Release tags"
  repository  = github_repository.jev_screening.name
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
