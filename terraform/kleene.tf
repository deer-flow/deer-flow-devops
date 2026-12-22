# Proposal: https://github.com/bytedance/deer-flow/issues/9623
resource "github_repository" "kleene" {
  name                   = "deerflow-extension-kleene"
  description            = "Agent runtimes rewrite, truncate, externalize, repair, and retry tool calls across multiple middleware layers between tool execution and the final physical model request. Subtle misbindings—such as cross-turn `tool_call_id` reuse pairing the wrong result (similar to issues recently fixed in #9261, #9546, and #9569), swapped tool arguments, silent…"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "kleene" {
  name        = "extension-kleene"
  description = "Maintainers of the kleene extension"
  privacy     = "closed"
}

resource "github_team_membership" "kleene" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.kleene.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "kleene" {
  team_id    = github_team.kleene.id
  repository = github_repository.kleene.name
  permission = "maintain"
}

resource "github_repository_collaborator" "kleene" {
  for_each   = toset(["lingyi-liang"])
  repository = github_repository.kleene.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "kleene_main" {
  name        = "main"
  repository  = github_repository.kleene.name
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

resource "github_repository_ruleset" "kleene_release_tags" {
  name        = "Release tags"
  repository  = github_repository.kleene.name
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
