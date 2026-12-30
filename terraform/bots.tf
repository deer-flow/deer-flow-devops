# Proposal: https://github.com/bytedance/deer-flow/issues/10035
resource "github_repository" "bots" {
  name                   = "deerflow-extension-bots"
  description            = "Adds a Bots page to the DeerFlow workspace: chat with always-on Bots that a separate Bot Host runs in their own sandboxes."
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "bots" {
  name        = "extension-bots"
  description = "Maintainers of the bots extension"
  privacy     = "closed"
}

resource "github_team_membership" "bots" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.bots.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "bots" {
  team_id    = github_team.bots.id
  repository = github_repository.bots.name
  permission = "maintain"
}

resource "github_repository_collaborator" "bots" {
  for_each   = toset(["yukooshima"])
  repository = github_repository.bots.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "bots_main" {
  name        = "main"
  repository  = github_repository.bots.name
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

resource "github_repository_ruleset" "bots_release_tags" {
  name        = "Release tags"
  repository  = github_repository.bots.name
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
