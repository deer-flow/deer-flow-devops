resource "github_repository" "report_sections" {
  name                   = "deerflow-extension-report-sections"
  description            = "Sectioned report writing extension for DeerFlow"
  visibility             = "public"
  auto_init              = true
  has_issues             = true
  has_wiki               = false
  delete_branch_on_merge = true
  archive_on_destroy     = true
  topics                 = ["deerflow-extension"]
}

resource "github_team" "report_sections" {
  name        = "extension-report-sections"
  description = "Maintainers of the report sections extension"
  privacy     = "closed"
}

resource "github_team_membership" "report_sections" {
  for_each = toset(["zhfeng"])
  team_id  = github_team.report_sections.id
  username = each.key
  role     = "maintainer"
}

moved {
  from = github_team_membership.report_sections
  to   = github_team_membership.report_sections["zhfeng"]
}

resource "github_team_repository" "report_sections" {
  team_id    = github_team.report_sections.id
  repository = github_repository.report_sections.name
  permission = "maintain"
}

resource "github_repository_ruleset" "report_sections_main" {
  name        = "main"
  repository  = github_repository.report_sections.name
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
    pull_request {
      required_approving_review_count = 1
      dismiss_stale_reviews_on_push   = true
    }

    required_status_checks {
      required_check {
        context        = "compatible-release / integration"
        integration_id = 15368
      }
    }
  }
}

resource "github_repository_ruleset" "report_sections_release_tags" {
  name        = "Release tags"
  repository  = github_repository.report_sections.name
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
