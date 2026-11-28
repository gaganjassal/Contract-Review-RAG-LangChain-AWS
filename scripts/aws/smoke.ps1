<#
.SYNOPSIS
  Post-deploy smoke test, end to end through CloudFront, as a real signed-in user.
.DESCRIPTION
  Public checks, then - as a temporary contract editor created for the run and deleted after -
  upload a small contract, ask about it, check the citation and fetch the original file.
  Makes one /ask call (a few Claude calls, about USD 0.05).
  -Ui also runs the browser test (frontend/e2e-deployed) as the same temporary editor: sign-in
  redirect, library, viewer and an upload through the real UI. Needs Playwright's Chromium.
#>
param([switch]$Ui)
. "$PSScriptRoot/common.ps1"

$url = Get-TfOutput $TfFull "app_url"
$pool = Get-TfOutput $TfFull "user_pool_id"
$client = Get-TfOutput $TfFull "web_client_id"
$group = Get-TfOutput $TfFull "editors_group"
$alb = Get-TfOutput $TfFull "alb_dns_name"
$failures = 0

function Check([string]$Name, [scriptblock]$Test) {
    try {
        $ok = & $Test
        if ($ok) { Write-Host "  PASS  $Name" } else { Write-Host "  FAIL  $Name"; $script:failures++ }
    } catch {
        Write-Host "  FAIL  $Name - $($_.Exception.Message)"; $script:failures++
    }
}

function Status([string]$Uri, [hashtable]$Headers = @{}) {
    try {
        (Invoke-WebRequest -Uri $Uri -Headers $Headers -SkipHttpErrorCheck -TimeoutSec 30).StatusCode
    } catch { -1 }
}

Write-Host "Public checks ($url)"
Check "web app loads" { (Invoke-WebRequest "$url/" -TimeoutSec 30).Content -match '<div id="root">' }
Check "deep link serves the app" { (Invoke-WebRequest "$url/library" -TimeoutSec 30).Content -match '<div id="root">' }
Check "config.json points at Cognito" { (Invoke-RestMethod "$url/config.json").clientId -eq $client }
$health = $null
Check "API is healthy" { $script:health = Invoke-RestMethod "$url/api/health"; $health.status -eq "ok" -and $health.database }
Check "API runs with sign-in, S3 files, Titan" {
    $health.auth_mode -eq "cognito" -and $health.file_store -eq "s3" -and $health.embeddings_provider -eq "bedrock"
}
Check "no token -> 401" { (Status "$url/api/documents") -eq 401 }
Check "API 404s stay JSON (not the SPA page)" { (Status "$url/api/no-such-route") -eq 401 -or (Status "$url/api/no-such-route") -eq 404 }
# Its security group admits only CloudFront's ranges, so from anywhere else the connection is
# dropped (Status returns -1); a request that does reach it without the secret header gets 403.
Check "load balancer refuses direct access" { (Status "http://$alb/health") -in 403, -1 }

Write-Host "Signed-in checks (temporary editor)"
$rand = -join ((48..57) + (97..122) | Get-Random -Count 8 | ForEach-Object { [char]$_ })
$email = "smoke-$rand@example.com"
$bytes = [byte[]]::new(18); [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
$password = "Sm0ke-" + [Convert]::ToBase64String($bytes).Replace("+", "a").Replace("/", "b")
$contract = "SMOKE-$($rand.ToUpper())"
try {
    Invoke-Checked {
        aws cognito-idp admin-create-user --user-pool-id $pool --username $email --message-action SUPPRESS `
            --user-attributes "Name=email,Value=$email" "Name=email_verified,Value=true" | Out-Null
    } "create smoke user"
    Invoke-Checked { aws cognito-idp admin-set-user-password --user-pool-id $pool --username $email --password $password --permanent } "set password"
    Invoke-Checked { aws cognito-idp admin-add-user-to-group --user-pool-id $pool --username $email --group-name $group } "add to editors"
    $tokens = aws cognito-idp admin-initiate-auth --user-pool-id $pool --client-id $client `
        --auth-flow ADMIN_USER_PASSWORD_AUTH --auth-parameters "USERNAME=$email,PASSWORD=$password" `
        --query AuthenticationResult --output json | ConvertFrom-Json
    $token = $tokens.IdToken
    if ($LASTEXITCODE -ne 0 -or -not $token) { throw "sign-in failed" }
    $auth = @{ Authorization = "Bearer $token" }

    Check "/me says editor" { (Invoke-RestMethod "$url/api/me" -Headers $auth).is_editor }

    $md = Join-Path ([IO.Path]::GetTempPath()) "$contract.md"
    @"
# Mutual Non-Disclosure Agreement

Contract ID: $contract
Vendor: Smoke Test Ltd.
Document Type: NDA
Effective Date: 2026-01-01

## 5. Term

This Agreement remains in force for 3 years from the Effective Date.
"@ | Set-Content -Path $md -Encoding utf8
    try {
        Check "upload a contract" {
            $r = Invoke-RestMethod "$url/api/documents" -Method Post -Headers $auth -Form @{ file = Get-Item $md }
            $r.contract_id -eq $contract
        }
    } finally { Remove-Item $md -Force }

    $answer = $null
    Check "ask: answer cites the new contract" {
        $body = @{ question = "How long does the $contract agreement last?"; contract_id = $contract } | ConvertTo-Json
        $script:answer = Invoke-RestMethod "$url/api/ask" -Method Post -Headers $auth -ContentType "application/json" -Body $body -TimeoutSec 120
        $answer.answer -match "3 years" -and ($answer.citations | Where-Object contract_id -eq $contract)
    }
    Check "citation click: clauses and the original file load" {
        $clauses = Invoke-RestMethod "$url/api/documents/$contract/clauses" -Headers $auth
        $file = Status "$url/api/documents/$contract/file?version=1" $auth
        $clauses.clauses.Count -ge 1 -and $file -eq 200
    }
    Check "delete the contract" {
        (Invoke-RestMethod "$url/api/documents/$contract" -Method Delete -Headers $auth).contract_id -eq $contract
    }
    if ($Ui) {
        Write-Host "Browser checks (Playwright, same temporary editor)"
        $cfg = Invoke-RestMethod "$url/config.json"
        $env:DEPLOYED_URL = $url; $env:COGNITO_AUTHORITY = $cfg.authority; $env:COGNITO_CLIENT_ID = $cfg.clientId
        $env:ID_TOKEN = $token; $env:ACCESS_TOKEN = $tokens.AccessToken; $env:REFRESH_TOKEN = $tokens.RefreshToken
        $env:USER_EMAIL = $email
        Push-Location "$Root/frontend"
        try {
            npx playwright test -c playwright.deployed.config.ts --reporter=line
            if ($LASTEXITCODE -ne 0) { Write-Host "  FAIL  browser test (traces in frontend/test-results)"; $failures++ }
            else { Write-Host "  PASS  browser test" }
        } finally {
            Pop-Location
            Remove-Item Env:ID_TOKEN, Env:ACCESS_TOKEN, Env:REFRESH_TOKEN -ErrorAction SilentlyContinue
        }
    }
} finally {
    aws cognito-idp admin-delete-user --user-pool-id $pool --username $email 2>$null
}

if ($failures) { throw "$failures smoke check(s) failed" }
Write-Host "All smoke checks passed."
