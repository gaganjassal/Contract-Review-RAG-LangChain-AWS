<#
.SYNOPSIS
  Invite someone to the deployed app. Cognito emails them a temporary password.
.DESCRIPTION
  Safe to re-run: an existing user is not invited twice, and -Editor only (re)adds the group.
  The pipeline calls it after every deploy for the ADMIN_EMAIL secret, and on demand for others.
.EXAMPLE
  ./scripts/aws/add-user.ps1 -Email alice@example.com -Editor   # may upload/delete contracts
  ./scripts/aws/add-user.ps1 -Email bob@example.com             # read and chat only
#>
param([Parameter(Mandatory)][string]$Email, [switch]$Editor)
. "$PSScriptRoot/common.ps1"

$pool = Get-TfOutput $TfFull "user_pool_id"
$Email = $Email.Trim().ToLowerInvariant()
aws cognito-idp admin-get-user --user-pool-id $pool --username $Email --output none 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Already a user; not inviting again."
} else {
    Invoke-Checked {
        aws cognito-idp admin-create-user --user-pool-id $pool --username $Email `
            --user-attributes "Name=email,Value=$Email" "Name=email_verified,Value=true" `
            --desired-delivery-mediums EMAIL --output none
    } "admin-create-user"
    Write-Host "Invited: Cognito has emailed a temporary password."
}
if ($Editor) {
    $group = Get-TfOutput $TfFull "editors_group"
    Invoke-Checked { aws cognito-idp admin-add-user-to-group --user-pool-id $pool --username $Email --group-name $group } "add to group"
    Write-Host "In the contract editors group."
}
Write-Host "Sign in at $(Get-TfOutput $TfFull 'app_url')"
