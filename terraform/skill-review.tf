# Proposal: https://github.com/bytedance/deer-flow/issues/9210
resource "github_repository" "skill_review" {
  name                   = "deerflow-extension-skill-review"
  description            = "Draft revisions to custom skills after tool-heavy DeerFlow runs for owner review and approval"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "skill_review" {
  name        = "extension-skill-review"
  description = "Maintainers of the skill-review extension"
  privacy     = "closed"
}

resource "github_team_membership" "skill_review" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.skill_review.id
  username = each.key
  role     = "maintainer"
}

resource "github_team_repository" "skill_review" {
  team_id    = github_team.skill_review.id
  repository = github_repository.skill_review.name
  permission = "maintain"
}

resource "github_repository_collaborator" "skill_review" {
  for_each   = toset(["shaojunying"])
  repository = github_repository.skill_review.name
  username   = each.key
  permission = "maintain"
}

resource "github_repository_ruleset" "skill_review_main" {
  name        = "main"
  repository  = github_repository.skill_review.name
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

resource "github_repository_ruleset" "skill_review_release_tags" {
  name        = "Release tags"
  repository  = github_repository.skill_review.name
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
