<#
.SYNOPSIS
  Deploy the full stack: registry -> image -> secrets -> infrastructure -> web app -> seed.
.DESCRIPTION
  Run after bootstrap.ps1. Shows the Terraform plan and asks before applying unless
  -AutoApprove. Starts billing (about USD 0.16/hour, see docs/infra.md) - run destroy.ps1 after
  the demo.
.EXAMPLE
  $env:AWS_PROFILE = "my-profile"; ./scripts/aws/deploy.ps1
#>
param([switch]$AutoApprove, [switch]$NoSeed)
. "$PSScriptRoot/common.ps1"

$approve = if ($AutoApprove) { @("-auto-approve") } else { @() }
$tag = Get-GitSha
Initialize-FullBackend

Write-Host "1/7 container registry"
Invoke-Checked { terraform -chdir="$TfFull" apply -input=false -auto-approve "-target=aws_ecr_repository.api" "-target=aws_ecr_lifecycle_policy.api" "-var=image_tag=$tag" } "apply ECR"
$repo = Get-TfOutput $TfFull "ecr_repository_url"
$registry = $repo.Split("/")[0]

Write-Host "2/7 build and push the API image ($tag)"
$login = aws ecr get-login-password
if ($LASTEXITCODE -ne 0) { throw "ecr get-login-password failed" }
Invoke-Docker @("login", "--username", "AWS", "--password-stdin", $registry) -Stdin $login
Invoke-Docker @("build", "--platform", "linux/amd64", "-f", "$Root/backend/Dockerfile", "-t", "${repo}:$tag", "$Root")
Invoke-Docker @("push", "${repo}:$tag")

Write-Host "3/7 secrets (the stack needs them before the API starts)"
Invoke-Checked { terraform -chdir="$TfFull" apply -input=false -auto-approve "-target=module.secrets" "-var=image_tag=$tag" } "apply secrets"
& "$PSScriptRoot/put-secrets.ps1"

Write-Host "4/7 infrastructure"
Invoke-Checked { terraform -chdir="$TfFull" apply -input=false @approve "-var=image_tag=$tag" } "terraform apply"

Write-Host "5/7 web app"
Push-Location "$Root/frontend"
try {
    Invoke-Checked { npm ci --no-audit --no-fund } "npm ci"
    Invoke-Checked { npm run build } "npm run build"
} finally { Pop-Location }
$site = Get-TfOutput $TfFull "site_bucket"
# config.json is owned by Terraform: never delete or overwrite it from here.
Invoke-Checked { aws s3 sync "$Root/frontend/dist" "s3://$site" --delete --exclude config.json --only-show-errors } "s3 sync"
$dist = Get-TfOutput $TfFull "distribution_id"
Invoke-Checked { aws cloudfront create-invalidation --distribution-id $dist --paths "/*" --output none } "invalidation"

Write-Host "6/7 wait for the API to become healthy"
$cluster = Get-TfOutput $TfFull "cluster_name"
$service = Get-TfOutput $TfFull "service_name"
Invoke-Checked { aws ecs wait services-stable --cluster $cluster --services $service } "ecs wait"

if (-not $NoSeed) {
    Write-Host "7/7 schema + sample library"
    & "$PSScriptRoot/seed.ps1"
}
Write-Host "`nDeployed: $(Get-TfOutput $TfFull 'app_url')"
Write-Host "Add yourself:  ./scripts/aws/add-user.ps1 -Email you@example.com -Editor"
Write-Host "Check it:      ./scripts/aws/smoke.ps1"
Write-Host "When done:     ./scripts/aws/destroy.ps1"
