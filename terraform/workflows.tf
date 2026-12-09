resource "github_repository" "workflows" {
  name                   = "deerflow-extension-workflows"
  description            = "Opt-in constrained script orchestration of public DeerFlow AgentRuns"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "workflows" {
  name        = "extension-workflows"
  description = "Maintainers of the workflows extension"
  privacy     = "closed"
}

resource "github_team_membership" "workflows" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.workflows.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "workflows" {
  team_id    = github_team.workflows.id
  repository = github_repository.workflows.name
  permission = "maintain"
}

resource "github_repository_ruleset" "workflows_main" {
  name        = "main"
  repository  = github_repository.workflows.name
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

resource "github_repository_ruleset" "workflows_release_tags" {
  name        = "Release tags"
  repository  = github_repository.workflows.name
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
