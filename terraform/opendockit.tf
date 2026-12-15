# Proposal: https://github.com/bytedance/deer-flow/issues/9243
resource "github_repository" "opendockit" {
  name                   = "deerflow-extension-opendockit"
  description            = "Convert legacy Office, Hangul, OpenDocument, RTF and email uploads to Markdown with OpenDocKit"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "opendockit" {
  name        = "extension-opendockit"
  description = "Maintainers of the opendockit extension"
  privacy     = "closed"
}

resource "github_team_membership" "opendockit" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.opendockit.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "opendockit" {
  team_id    = github_team.opendockit.id
  repository = github_repository.opendockit.name
  permission = "maintain"
}

resource "github_repository_collaborator" "opendockit" {
  for_each   = toset(["hyeonsang010716"])
  repository = github_repository.opendockit.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "opendockit_main" {
  name        = "main"
  repository  = github_repository.opendockit.name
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

resource "github_repository_ruleset" "opendockit_release_tags" {
  name        = "Release tags"
  repository  = github_repository.opendockit.name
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
