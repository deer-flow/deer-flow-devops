resource "github_repository" "weknora" {
  name                   = "deerflow-extension-weknora"
  description            = "Read-only WeKnora retrieval and scope provider for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "weknora" {
  name        = "extension-weknora"
  description = "Maintainers of the weknora extension"
  privacy     = "closed"
}

resource "github_team_membership" "weknora" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.weknora.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "weknora" {
  team_id    = github_team.weknora.id
  repository = github_repository.weknora.name
  permission = "maintain"
}

resource "github_repository_ruleset" "weknora_main" {
  name        = "main"
  repository  = github_repository.weknora.name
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

resource "github_repository_ruleset" "weknora_release_tags" {
  name        = "Release tags"
  repository  = github_repository.weknora.name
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
