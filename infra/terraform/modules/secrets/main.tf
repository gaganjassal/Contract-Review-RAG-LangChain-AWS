# One JSON secret for the app's own credentials:
#   {"ANTHROPIC_API_KEY": ..., "OPENAI_API_KEY": ..., "LANGSMITH_API_KEY": ..., "PII_TOKEN_SECRET": ...}
# Terraform creates the secret but never its value, so API keys never enter Terraform state or
# CI logs: scripts/aws/put-secrets.ps1 (or the deploy workflow) writes the value.
# The database password is NOT here: RDS manages its own secret.
# recovery_window_in_days = 0 deletes it immediately on destroy, so the name is free next time.

resource "aws_secretsmanager_secret" "app" {
  #checkov:skip=CKV_AWS_149:AWS-managed Secrets Manager key; a CMK would outlive destroy
  #checkov:skip=CKV2_AWS_57:Third-party API keys are rotated at the provider, then re-put with put-secrets.ps1
  name                    = "${var.name}/app"
  description             = "ContractReview API keys and the PII token secret"
  recovery_window_in_days = 0
}
