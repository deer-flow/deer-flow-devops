# Proposal: https://github.com/bytedance/deer-flow/issues/9744
resource "github_repository" "vicevox" {
  name                   = "deerflow-extension-vicevox"
  description            = "DeerFlow tools that put the videos, images, PDFs and text a run makes on your own social accounts through ViceVox, as calendar drafts by default."
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "vicevox" {
  name        = "extension-vicevox"
  description = "Maintainers of the vicevox extension"
  privacy     = "closed"
}

resource "github_team_membership" "vicevox" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.vicevox.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "vicevox" {
  team_id    = github_team.vicevox.id
  repository = github_repository.vicevox.name
  permission = "maintain"
}

resource "github_repository_collaborator" "vicevox" {
  for_each   = toset(["zhom"])
  repository = github_repository.vicevox.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "vicevox_main" {
  name        = "main"
  repository  = github_repository.vicevox.name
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

resource "github_repository_ruleset" "vicevox_release_tags" {
  name        = "Release tags"
  repository  = github_repository.vicevox.name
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
