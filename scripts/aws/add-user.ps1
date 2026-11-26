<#
.SYNOPSIS
  Invite someone to the deployed app. Cognito emails them a temporary password.
.EXAMPLE
  ./scripts/aws/add-user.ps1 -Email alice@example.com -Editor   # may upload/delete contracts
  ./scripts/aws/add-user.ps1 -Email bob@example.com             # read and chat only
#>
param([Parameter(Mandatory)][string]$Email, [switch]$Editor)
. "$PSScriptRoot/common.ps1"

$pool = Get-TfOutput $TfFull "user_pool_id"
Invoke-Checked {
    aws cognito-idp admin-create-user --user-pool-id $pool --username $Email `
        --user-attributes "Name=email,Value=$Email" "Name=email_verified,Value=true" `
        --desired-delivery-mediums EMAIL --output none
} "admin-create-user"
if ($Editor) {
    $group = Get-TfOutput $TfFull "editors_group"
    Invoke-Checked { aws cognito-idp admin-add-user-to-group --user-pool-id $pool --username $Email --group-name $group } "add to group"
}
Write-Host "Invited $Email$(if ($Editor) { ' as a contract editor' }). They sign in at $(Get-TfOutput $TfFull 'app_url')"
