resource "github_repository" "skill_evolution" {
  name                   = "deerflow-extension-skill-evolution"
  description            = "Evidence-gated skill evolution for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "skill_evolution" {
  name        = "extension-skill-evolution"
  description = "Maintainers of the skill evolution extension"
  privacy     = "closed"
}

resource "github_team_membership" "skill_evolution" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.skill_evolution.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "skill_evolution" {
  team_id    = github_team.skill_evolution.id
  repository = github_repository.skill_evolution.name
  permission = "maintain"
}

resource "github_repository_ruleset" "skill_evolution_main" {
  name        = "main"
  repository  = github_repository.skill_evolution.name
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

resource "github_repository_ruleset" "skill_evolution_release_tags" {
  name        = "Release tags"
  repository  = github_repository.skill_evolution.name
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
