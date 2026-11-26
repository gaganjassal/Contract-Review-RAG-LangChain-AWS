variable "project" {
  description = "Name prefix for every resource."
  type        = string
  default     = "contractreview"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "github_owner" {
  description = "GitHub account that owns the repository (for the OIDC trust)."
  type        = string
  default     = "gaganjassal"
}

variable "github_repo" {
  type    = string
  default = "Contract-Review-RAG-LangChain-AWS"
}

variable "github_deploy_branch" {
  description = "Branch whose workflow runs may assume the deploy role (GitHub Free has no environments for private repos)."
  type        = string
  default     = "main"
}

variable "create_github_oidc_provider" {
  description = "false if the account already has the token.actions.githubusercontent.com provider."
  type        = bool
  default     = true
}

variable "budget_email" {
  description = "Where budget alerts go. Leave empty to skip the budget. Set it in terraform.tfvars (git-ignored) or TF_VAR_budget_email - never commit it."
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  type    = number
  default = 30
}
