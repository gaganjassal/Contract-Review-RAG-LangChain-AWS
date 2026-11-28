<#
.SYNOPSIS
  Remove the whole stack, then prove nothing billable is left.
.DESCRIPTION
  Shows the destroy plan and asks first unless -AutoApprove. Keeps the bootstrap stack (state
  bucket, GitHub roles, budget), which costs nothing while idle.
#>
param([switch]$AutoApprove, [switch]$SkipLeftovers)
. "$PSScriptRoot/common.ps1"

$approve = @(if ($AutoApprove) { "-auto-approve" }) # @(...) outside: an `if` unwraps a 1-item array, and splatting a string passes its characters
Initialize-FullBackend
Invoke-Checked { terraform -chdir="$TfFull" destroy -input=false @approve } "terraform destroy"
if (-not $SkipLeftovers) { & "$PSScriptRoot/leftovers.ps1" } # CI runs it as its own step
