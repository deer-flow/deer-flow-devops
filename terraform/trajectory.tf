# Proposal: https://github.com/bytedance/deer-flow/issues/9284
resource "github_repository" "trajectory" {
  name                   = "deerflow-extension-trajectory"
  description            = "Inspect saved DeerFlow runs, tool calls, subagent traces and context compaction"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "trajectory" {
  name        = "extension-trajectory"
  description = "Maintainers of the trajectory extension"
  privacy     = "closed"
}

resource "github_team_membership" "trajectory" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.trajectory.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "trajectory" {
  team_id    = github_team.trajectory.id
  repository = github_repository.trajectory.name
  permission = "maintain"
}

resource "github_repository_collaborator" "trajectory" {
  for_each   = toset(["xypang33-sketch"])
  repository = github_repository.trajectory.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "trajectory_main" {
  name        = "main"
  repository  = github_repository.trajectory.name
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

resource "github_repository_ruleset" "trajectory_release_tags" {
  name        = "Release tags"
  repository  = github_repository.trajectory.name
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
