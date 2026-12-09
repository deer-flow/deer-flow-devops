resource "github_repository" "retrieval" {
  name                   = "deerflow-extension-retrieval"
  description            = "Offline retrieval and tool artifacts for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "retrieval" {
  name        = "extension-retrieval"
  description = "Maintainers of the retrieval extension"
  privacy     = "closed"
}

resource "github_team_membership" "retrieval" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.retrieval.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "retrieval" {
  team_id    = github_team.retrieval.id
  repository = github_repository.retrieval.name
  permission = "maintain"
}

resource "github_repository_ruleset" "retrieval_main" {
  name        = "main"
  repository  = github_repository.retrieval.name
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

resource "github_repository_ruleset" "retrieval_release_tags" {
  name        = "Release tags"
  repository  = github_repository.retrieval.name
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
