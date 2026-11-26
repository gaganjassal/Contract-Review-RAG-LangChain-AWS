<#
.SYNOPSIS
  One time, after bootstrap: copy what GitHub Actions needs into the repository's secrets.
.DESCRIPTION
  AWS_PLAN_ROLE_ARN, AWS_DEPLOY_ROLE_ARN and TF_STATE_BUCKET come from the bootstrap outputs;
  ANTHROPIC_API_KEY and LANGSMITH_API_KEY from the environment or the repo's .env. Each value
  is piped to `gh secret set` on stdin, so it never appears on a command line, in the console
  or in a file. Needs the GitHub CLI signed in (`gh auth status`).
.EXAMPLE
  ./scripts/aws/github-secrets.ps1
#>
. "$PSScriptRoot/common.ps1"

$repo = (gh repo view --json nameWithOwner -q .nameWithOwner).Trim()
if ($LASTEXITCODE -ne 0 -or -not $repo) { throw "gh could not resolve the repository (is gh signed in?)" }

function Get-Key([string]$Key) {
    $v = [Environment]::GetEnvironmentVariable($Key)
    if (-not $v) { $v = Read-DotEnv $Key }
    return $v
}

$secrets = [ordered]@{
    AWS_PLAN_ROLE_ARN   = Get-TfOutput $TfBootstrap "github_plan_role_arn"
    AWS_DEPLOY_ROLE_ARN = Get-TfOutput $TfBootstrap "github_deploy_role_arn"
    TF_STATE_BUCKET     = Get-TfOutput $TfBootstrap "state_bucket"
    ANTHROPIC_API_KEY   = Get-Key "ANTHROPIC_API_KEY"
    LANGSMITH_API_KEY   = Get-Key "LANGSMITH_API_KEY"
}
if (-not $secrets.ANTHROPIC_API_KEY) { throw "ANTHROPIC_API_KEY is not set (environment or .env)" }

foreach ($name in $secrets.Keys) {
    $value = $secrets[$name]
    if (-not $value) { Write-Host "  skipped $name (no value)"; continue }
    Invoke-Checked { $value | gh secret set $name --repo $repo } "gh secret set $name"
    Write-Host "  set $name"
}
Write-Host "GitHub secrets updated for $repo."
