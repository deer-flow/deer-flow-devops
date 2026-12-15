# Proposal: https://github.com/bytedance/deer-flow/issues/9206
resource "github_repository" "notebook_preview" {
  name                   = "deerflow-extension-notebook-preview"
  description            = "Preview Jupyter notebook cells and saved text and PNG outputs in the DeerFlow artifact panel"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "notebook_preview" {
  name        = "extension-notebook-preview"
  description = "Maintainers of the notebook-preview extension"
  privacy     = "closed"
}

resource "github_team_membership" "notebook_preview" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.notebook_preview.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "notebook_preview" {
  team_id    = github_team.notebook_preview.id
  repository = github_repository.notebook_preview.name
  permission = "maintain"
}

resource "github_repository_collaborator" "notebook_preview" {
  for_each   = toset(["jabrailkhalil"])
  repository = github_repository.notebook_preview.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "notebook_preview_main" {
  name        = "main"
  repository  = github_repository.notebook_preview.name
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

resource "github_repository_ruleset" "notebook_preview_release_tags" {
  name        = "Release tags"
  repository  = github_repository.notebook_preview.name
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
