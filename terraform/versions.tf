terraform {
  required_version = ">= 1.6.0"
  required_providers {
    github = {
      source  = "integrations/github"
      version = "~> 6.0"
    }
  }
}

variable "maintainer" {
  description = "GitHub login of the pilot extension maintainer"
  type        = string
}

provider "github" {
  owner = "deer-flow"
}
