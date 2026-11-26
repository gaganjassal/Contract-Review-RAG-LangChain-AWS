# Shared helpers for the AWS scripts. Dot-source it:  . "$PSScriptRoot/common.ps1"
#
# Every script uses the AWS CLI profile in $env:AWS_PROFILE (e.g. `$env:AWS_PROFILE = "my-sso"`)
# and region $env:AWS_REGION (default us-east-1). Nothing here prints secret values or the
# account ID.

$ErrorActionPreference = "Stop"
$Root = Resolve-Path "$PSScriptRoot/../.."
$TfBootstrap = Join-Path $Root "infra/terraform/bootstrap"
$TfFull = Join-Path $Root "infra/terraform/envs/full"
if (-not $env:AWS_REGION) { $env:AWS_REGION = "us-east-1" }

# Terraform's S3 backend doesn't understand every profile type the AWS CLI does (e.g. an
# `aws login` session or some SSO setups), so turn the profile into short-lived environment
# credentials for this process. Values stay in memory and are never printed. CI already has
# environment credentials from OIDC, so this is skipped there.
# Environment keys take precedence over AWS_PROFILE for the CLI and Terraform. They're refreshed
# on every run (CR_EXPORTED_CREDS marks keys we put there), so expired copies never linger.
if ($env:AWS_PROFILE -and (-not $env:AWS_ACCESS_KEY_ID -or $env:CR_EXPORTED_CREDS)) {
    Remove-Item Env:AWS_ACCESS_KEY_ID, Env:AWS_SECRET_ACCESS_KEY, Env:AWS_SESSION_TOKEN -ErrorAction SilentlyContinue
    $exported = aws configure export-credentials --format process 2>$null
    if ($LASTEXITCODE -eq 0 -and $exported) {
        $c = $exported | ConvertFrom-Json
        $env:AWS_ACCESS_KEY_ID = $c.AccessKeyId
        $env:AWS_SECRET_ACCESS_KEY = $c.SecretAccessKey
        if ($c.SessionToken) { $env:AWS_SESSION_TOKEN = $c.SessionToken }
        $env:CR_EXPORTED_CREDS = "1"
    }
}

function Invoke-Checked {
    # Run a native command and stop on a non-zero exit code.
    param([scriptblock]$Block, [string]$What)
    & $Block
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)" }
}

function Get-TfOutput([string]$Dir, [string]$Name) {
    # A fresh checkout (a CI job) hasn't initialised envs/full yet: do it once, quietly.
    if ($Dir -eq $TfFull -and -not (Test-Path (Join-Path $TfFull ".terraform/terraform.tfstate"))) {
        Initialize-FullBackend | Out-Host
    }
    $v = terraform -chdir="$Dir" output -raw $Name 2>$null
    if ($LASTEXITCODE -ne 0) { throw "terraform output '$Name' not found in $Dir - has it been applied?" }
    return $v
}

function Initialize-FullBackend {
    # backend.hcl holds the state bucket name (it contains the account ID, so it's git-ignored).
    $hcl = Join-Path $TfFull "backend.hcl"
    if (-not (Test-Path $hcl)) {
        # CI has no local bootstrap state: it passes the bucket name as TF_STATE_BUCKET.
        $bucket = if ($env:TF_STATE_BUCKET) { $env:TF_STATE_BUCKET } else { Get-TfOutput $TfBootstrap "state_bucket" }
        @"
bucket = "$bucket"
key    = "contractreview/full.tfstate"
region = "$($env:AWS_REGION)"
"@ | Set-Content -Path $hcl -Encoding utf8
    }
    Invoke-Checked { terraform -chdir="$TfFull" init -input=false -reconfigure "-backend-config=backend.hcl" } "terraform init"
}

function Get-GitSha {
    # CI passes the tag it built so every step of a run uses the same image.
    if ($env:IMAGE_TAG) { return $env:IMAGE_TAG }
    $sha = (git -C $Root rev-parse --short=12 HEAD).Trim()
    $dirty = git -C $Root status --porcelain
    if ($dirty) { $sha = "$sha-dirty-$(Get-Date -Format yyyyMMddHHmmss)" } # tags are immutable
    return $sha
}

function Invoke-Docker {
    # Docker Desktop if installed, otherwise the Docker engine inside WSL (paths translated).
    param([string[]]$DockerArgs, [string]$Stdin)
    $native = Get-Command docker -ErrorAction SilentlyContinue
    if ($native) {
        if ($Stdin) { $Stdin | docker @DockerArgs } else { docker @DockerArgs }
    } else {
        $translated = $DockerArgs | ForEach-Object {
            if ($_ -match '^[A-Za-z]:\\') { (wsl wslpath -a ($_ -replace '\\', '/')).Trim() } else { $_ }
        }
        if ($Stdin) { $Stdin | wsl docker @translated } else { wsl docker @translated }
    }
    if ($LASTEXITCODE -ne 0) { throw "docker $($DockerArgs[0]) failed (exit $LASTEXITCODE)" }
}

function Read-DotEnv([string]$Key) {
    # A value from the repository's .env, without echoing it.
    $envFile = Join-Path $Root ".env"
    if (-not (Test-Path $envFile)) { return "" }
    foreach ($line in Get-Content $envFile) {
        if ($line -match "^\s*$Key\s*=\s*(.*)\s*$") { return $Matches[1].Trim('"', "'", ' ') }
    }
    return ""
}
