resource "github_repository" "run_postmortem" {
  name                   = "deerflow-extension-run-postmortem"
  description            = "Explain completed DeerFlow runs from recorded evidence"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "run_postmortem" {
  name        = "extension-run-postmortem"
  description = "Maintainers of the run postmortem extension"
  privacy     = "closed"
}

resource "github_team_membership" "run_postmortem" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.run_postmortem.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "run_postmortem" {
  team_id    = github_team.run_postmortem.id
  repository = github_repository.run_postmortem.name
  permission = "maintain"
}

resource "github_repository_ruleset" "run_postmortem_main" {
  name        = "main"
  repository  = github_repository.run_postmortem.name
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

resource "github_repository_ruleset" "run_postmortem_release_tags" {
  name        = "Release tags"
  repository  = github_repository.run_postmortem.name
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

removed {
  from = github_app_installation_repository.run_postmortem

  lifecycle {
    destroy = false
  }
}
