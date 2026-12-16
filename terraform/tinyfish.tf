# Proposal: https://github.com/bytedance/deer-flow/issues/9302
resource "github_repository" "tinyfish" {
  name                   = "deerflow-extension-tinyfish"
  description            = "Provide DeerFlow web search and web fetch tools backed by TinyFish Search and Fetch"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "tinyfish" {
  name        = "extension-tinyfish"
  description = "Maintainers of the tinyfish extension"
  privacy     = "closed"
}

resource "github_team_membership" "tinyfish" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.tinyfish.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "tinyfish" {
  team_id    = github_team.tinyfish.id
  repository = github_repository.tinyfish.name
  permission = "maintain"
}

resource "github_repository_collaborator" "tinyfish" {
  for_each   = toset(["keithzhai"])
  repository = github_repository.tinyfish.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "tinyfish_main" {
  name        = "main"
  repository  = github_repository.tinyfish.name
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

resource "github_repository_ruleset" "tinyfish_release_tags" {
  name        = "Release tags"
  repository  = github_repository.tinyfish.name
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
