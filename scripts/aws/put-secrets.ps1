<#
.SYNOPSIS
  Write the app's API keys into its Secrets Manager secret (never into Terraform).
.DESCRIPTION
  Reads ANTHROPIC_API_KEY and LANGSMITH_API_KEY from the environment or the repo's .env.
  PII_TOKEN_SECRET is kept if the secret already has one (changing it would orphan every stored
  token), otherwise a random 48-byte value is generated. Values are never printed.
#>
. "$PSScriptRoot/common.ps1"

$name = Get-TfOutput $TfFull "app_secret_name"

function Get-Key([string]$Key) {
    $v = [Environment]::GetEnvironmentVariable($Key)
    if (-not $v) { $v = Read-DotEnv $Key }
    return $v
}

$existing = @{}
$current = aws secretsmanager get-secret-value --secret-id $name --query SecretString --output text 2>$null
if ($LASTEXITCODE -eq 0 -and $current) { $existing = $current | ConvertFrom-Json -AsHashtable }

$pii = $existing["PII_TOKEN_SECRET"]
if (-not $pii) {
    $bytes = [byte[]]::new(48); [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    $pii = [Convert]::ToBase64String($bytes)
}
$anthropic = Get-Key "ANTHROPIC_API_KEY"
if (-not $anthropic) { throw "ANTHROPIC_API_KEY is not set (environment or .env)" }

$value = @{
    ANTHROPIC_API_KEY = $anthropic
    LANGSMITH_API_KEY = (Get-Key "LANGSMITH_API_KEY")
    PII_TOKEN_SECRET  = $pii
} | ConvertTo-Json -Compress

# Pass the JSON through a temp file, not the command line (visible to other processes).
$tmp = New-TemporaryFile
try {
    [IO.File]::WriteAllText($tmp, $value, (New-Object Text.UTF8Encoding $false))
    Invoke-Checked { aws secretsmanager put-secret-value --secret-id $name --secret-string "file://$tmp" --output none } "put-secret-value"
} finally {
    Remove-Item $tmp -Force
}
Write-Host "Secret $name updated (ANTHROPIC_API_KEY, LANGSMITH_API_KEY, PII_TOKEN_SECRET)."
