# Proposal: https://github.com/bytedance/deer-flow/issues/9752
resource "github_repository" "research_evidence" {
  name                   = "deerflow-extension-research-evidence"
  description            = "An opt-in DeerFlow extension that connects report claims to authorized passages from uploads and private knowledge sources and checks calculations against those passages."
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "research_evidence" {
  name        = "extension-research-evidence"
  description = "Maintainers of the research-evidence extension"
  privacy     = "closed"
}

resource "github_team_membership" "research_evidence" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.research_evidence.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "research_evidence" {
  team_id    = github_team.research_evidence.id
  repository = github_repository.research_evidence.name
  permission = "maintain"
}

resource "github_repository_collaborator" "research_evidence" {
  for_each   = toset(["willemjiang"])
  repository = github_repository.research_evidence.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "research_evidence_main" {
  name        = "main"
  repository  = github_repository.research_evidence.name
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

resource "github_repository_ruleset" "research_evidence_release_tags" {
  name        = "Release tags"
  repository  = github_repository.research_evidence.name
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
