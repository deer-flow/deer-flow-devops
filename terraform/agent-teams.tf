resource "github_repository" "agent_teams" {
  name                   = "deerflow-extension-agent-teams"
  description            = "Peer collaboration between full DeerFlow Custom Agents"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "agent_teams" {
  name        = "extension-agent-teams"
  description = "Maintainers of the agent-teams extension"
  privacy     = "closed"
}

resource "github_team_membership" "agent_teams" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.agent_teams.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "agent_teams" {
  team_id    = github_team.agent_teams.id
  repository = github_repository.agent_teams.name
  permission = "maintain"
}

resource "github_repository_ruleset" "agent_teams_main" {
  name        = "main"
  repository  = github_repository.agent_teams.name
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

resource "github_repository_ruleset" "agent_teams_release_tags" {
  name        = "Release tags"
  repository  = github_repository.agent_teams.name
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
