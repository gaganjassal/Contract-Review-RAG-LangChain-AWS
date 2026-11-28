<#
.SYNOPSIS
  One-time setup: Terraform state bucket, GitHub OIDC roles and the budget alert.
.EXAMPLE
  $env:AWS_PROFILE = "my-profile"; $env:TF_VAR_budget_email = "me@example.com"
  ./scripts/aws/bootstrap.ps1            # plan, then apply after you confirm
#>
param([switch]$AutoApprove)
. "$PSScriptRoot/common.ps1"

Invoke-Checked { terraform -chdir="$TfBootstrap" init -input=false } "terraform init (bootstrap)"
# An account has at most one GitHub OIDC provider: reuse it if another project created it.
$providers = aws iam list-open-id-connect-providers --query "OpenIDConnectProviderList[].Arn" --output text
if ($providers -match "token\.actions\.githubusercontent\.com") {
    $env:TF_VAR_create_github_oidc_provider = "false"
    Write-Host "Reusing the account's existing GitHub OIDC provider."
}
# Newer repos sign OIDC tokens with immutable subjects (repo:<owner>@<id>/<repo>@<id>:...);
# the roles must trust that prefix too. Read at run time so the IDs are never committed.
$oidc = gh api "repos/{owner}/{repo}/actions/oidc/customization/sub" 2>$null | ConvertFrom-Json
if ($LASTEXITCODE -eq 0 -and $oidc.use_immutable_subject -and $oidc.sub_claim_prefix) {
    $env:TF_VAR_github_sub_prefix = $oidc.sub_claim_prefix
    Write-Host "GitHub uses immutable OIDC subjects for this repo; trusting both formats."
}
$approve = @(if ($AutoApprove) { "-auto-approve" }) # @(...) outside: an `if` unwraps a 1-item array, and splatting a string passes its characters
Invoke-Checked { terraform -chdir="$TfBootstrap" apply -input=false @approve } "terraform apply (bootstrap)"
Initialize-FullBackend
Write-Host "Bootstrap done. Next: ./scripts/aws/github-secrets.ps1 sets the GitHub repository secrets"
Write-Host "  AWS_PLAN_ROLE_ARN, AWS_DEPLOY_ROLE_ARN, TF_STATE_BUCKET, ANTHROPIC_API_KEY, LANGSMITH_API_KEY"
