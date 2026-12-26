# Proposal: https://github.com/bytedance/deer-flow/issues/9328
resource "github_repository" "anysearch" {
  name                   = "deerflow-extension-anysearch"
  description            = "Opt-in AnySearch tools for web search, fetch, category discovery, and batch search"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "anysearch" {
  name        = "extension-anysearch"
  description = "Maintainers of the anysearch extension"
  privacy     = "closed"
}

resource "github_team_membership" "anysearch" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.anysearch.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "anysearch" {
  team_id    = github_team.anysearch.id
  repository = github_repository.anysearch.name
  permission = "maintain"
}

resource "github_repository_collaborator" "anysearch" {
  for_each   = toset(["hieutran0413"])
  repository = github_repository.anysearch.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "anysearch_main" {
  name        = "main"
  repository  = github_repository.anysearch.name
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

resource "github_repository_ruleset" "anysearch_release_tags" {
  name        = "Release tags"
  repository  = github_repository.anysearch.name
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
