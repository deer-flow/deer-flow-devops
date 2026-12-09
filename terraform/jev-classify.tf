resource "github_repository" "jev_classify" {
  name                   = "deerflow-extension-jev-classify"
  description            = "Opt-in text-list classification for DeerFlow through Jev or an OpenAI-compatible chat endpoint"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "jev_classify" {
  name        = "extension-jev-classify"
  description = "Maintainers of the jev-classify extension"
  privacy     = "closed"
}

resource "github_team_membership" "jev_classify" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.jev_classify.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "jev_classify" {
  team_id    = github_team.jev_classify.id
  repository = github_repository.jev_classify.name
  permission = "maintain"
}

resource "github_repository_ruleset" "jev_classify_main" {
  name        = "main"
  repository  = github_repository.jev_classify.name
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

resource "github_repository_ruleset" "jev_classify_release_tags" {
  name        = "Release tags"
  repository  = github_repository.jev_classify.name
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
