<#
.SYNOPSIS
  Show what `deploy` would create or change. Makes no changes.
.PARAMETER Local
  Plan against an empty local state, before bootstrap has created the state bucket. A temporary
  local_override.tf switches the backend to local for the run, then is removed.
.PARAMETER Out
  Also save the plan to this file (CI summarises it into a pull request comment).
#>
param([switch]$Local, [string]$Out)
. "$PSScriptRoot/common.ps1"

$override = Join-Path $TfFull "local_override.tf"
try {
    if ($Local) {
        'terraform {' + "`n" + '  backend "local" {}' + "`n" + '}' | Set-Content $override -Encoding utf8
        Invoke-Checked { terraform -chdir="$TfFull" init -input=false -reconfigure } "terraform init"
    } else {
        Initialize-FullBackend
    }
    $save = if ($Out) { @("-out", $Out) } else { @() } # not -out=x.y: PowerShell splits it at the dot
    Invoke-Checked { terraform -chdir="$TfFull" plan -input=false "-var=image_tag=$(Get-GitSha)" @save } "terraform plan"
} finally {
    if ($Local) { Remove-Item $override -ErrorAction SilentlyContinue }
}
