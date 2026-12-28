# Proposal: https://github.com/bytedance/deer-flow/issues/9356
resource "github_repository" "render_sandbox" {
  name                   = "deerflow-extension-render-sandbox"
  description            = "Run DeerFlow sandbox workloads in Render Sandboxes"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "render_sandbox" {
  name        = "extension-render-sandbox"
  description = "Maintainers of the render-sandbox extension"
  privacy     = "closed"
}

resource "github_team_membership" "render_sandbox" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.render_sandbox.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "render_sandbox" {
  team_id    = github_team.render_sandbox.id
  repository = github_repository.render_sandbox.name
  permission = "maintain"
}

resource "github_repository_collaborator" "render_sandbox" {
  for_each   = toset(["patrickatrender"])
  repository = github_repository.render_sandbox.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "render_sandbox_main" {
  name        = "main"
  repository  = github_repository.render_sandbox.name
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

resource "github_repository_ruleset" "render_sandbox_release_tags" {
  name        = "Release tags"
  repository  = github_repository.render_sandbox.name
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
