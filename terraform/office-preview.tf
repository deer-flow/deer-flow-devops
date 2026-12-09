resource "github_repository" "office_preview" {
  name                   = "deerflow-extension-office-preview"
  description            = "Local Office file previews for DeerFlow artifact panels"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "office_preview" {
  name        = "extension-office-preview"
  description = "Maintainers of the Office preview extension"
  privacy     = "closed"
}

resource "github_team_membership" "office_preview" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.office_preview.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "office_preview" {
  team_id    = github_team.office_preview.id
  repository = github_repository.office_preview.name
  permission = "maintain"
}

resource "github_repository_ruleset" "office_preview_main" {
  name        = "main"
  repository  = github_repository.office_preview.name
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

resource "github_repository_ruleset" "office_preview_release_tags" {
  name        = "Release tags"
  repository  = github_repository.office_preview.name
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
