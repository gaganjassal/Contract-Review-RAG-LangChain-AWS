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
$approve = if ($AutoApprove) { @("-auto-approve") } else { @() }
Invoke-Checked { terraform -chdir="$TfBootstrap" apply -input=false @approve } "terraform apply (bootstrap)"
Initialize-FullBackend
Write-Host "Bootstrap done. GitHub secrets to set (values from 'terraform -chdir=infra/terraform/bootstrap output'):"
Write-Host "  AWS_PLAN_ROLE_ARN   (repository secret)"
Write-Host "  AWS_DEPLOY_ROLE_ARN (secret of the 'aws-full' environment, with you as required reviewer)"
