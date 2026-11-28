<#
.SYNOPSIS
  Turn a saved plan into a short Markdown summary: the totals and one line per resource.
.DESCRIPTION
  Lists resource addresses and actions only - never attribute values - so the summary carries
  no account IDs, ARNs or secrets and is safe to post as a pull request comment.
.EXAMPLE
  ./scripts/aws/plan.ps1 -Out tfplan; ./scripts/aws/plan-summary.ps1 -Plan tfplan -Output plan.md
#>
param([Parameter(Mandatory)][string]$Plan, [Parameter(Mandatory)][string]$Output)
. "$PSScriptRoot/common.ps1"

$json = terraform -chdir="$TfFull" show -json $Plan | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "terraform show failed" }

$symbol = @{ create = "+"; update = "~"; delete = "-"; "delete,create" = "-/+"; "create,delete" = "+/-" }
$rows = foreach ($rc in $json.resource_changes) {
    $act = ($rc.change.actions -join ",")
    if ($act -in @("no-op", "read")) { continue }
    [pscustomobject]@{ Action = $act; Symbol = $symbol[$act] ?? $act; Address = $rc.address }
}
$count = { param($a) @($rows | Where-Object { $_.Action -match $a }).Count }
$add = & $count "create"; $change = & $count "^update$"; $destroy = & $count "delete"

$lines = @(
    "<!-- terraform-plan:full -->",
    "### ``terraform plan`` - envs/full",
    "",
    "**$add to add, $change to change, $destroy to destroy** (commit ``$(Get-GitSha)``)",
    ""
)
if ($rows) {
    $lines += "<details><summary>Resources</summary>", "", "| | Resource |", "|---|---|"
    $lines += $rows | Sort-Object Address | ForEach-Object { "| ``$($_.Symbol)`` | ``$($_.Address)`` |" }
    $lines += "", "</details>"
} else {
    $lines += "No changes."
}
$lines += "", "_Addresses and actions only; full output is in the job log._"
$lines -join "`n" | Set-Content -Path $Output -Encoding utf8
Write-Host "Plan: $add to add, $change to change, $destroy to destroy."
