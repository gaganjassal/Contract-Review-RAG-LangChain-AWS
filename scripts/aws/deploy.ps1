<#
.SYNOPSIS
  Deploy the full stack: registry -> image -> secrets -> infrastructure -> web app -> wait -> seed.
.DESCRIPTION
  Normally run by GitHub Actions (.github/workflows/aws.yml), which calls one -Step at a time so
  each stage is its own named step in the run. Locally, no -Step runs them all in order.
  Locally it shows the Terraform plan and asks before applying unless -AutoApprove.
  Starts billing (about USD 0.18/hour, see docs/infra.md) - destroy after the demo.
.PARAMETER Step
  all (default), registry, image, secrets, infra, web, wait or seed.
.EXAMPLE
  $env:AWS_PROFILE = "my-profile"; ./scripts/aws/deploy.ps1
  ./scripts/aws/deploy.ps1 -Step web        # just rebuild and upload the web app
#>
param(
    [ValidateSet("all", "registry", "image", "secrets", "infra", "web", "wait", "seed")]
    [string]$Step = "all",
    [switch]$AutoApprove,
    [switch]$NoSeed
)
. "$PSScriptRoot/common.ps1"

$approve = @(if ($AutoApprove) { "-auto-approve" }) # @(...) outside: an `if` unwraps a 1-item array, and splatting a string passes its characters
$tag = Get-GitSha
Initialize-FullBackend

function Step-Registry {
    Invoke-Checked { terraform -chdir="$TfFull" apply -input=false -auto-approve "-target=aws_ecr_repository.api" "-target=aws_ecr_lifecycle_policy.api" "-var=image_tag=$tag" } "apply ECR"
}

function Step-Image {
    # CI builds with docker/build-push-action instead (layer cache); this is the local path.
    $repo = Get-TfOutput $TfFull "ecr_repository_url"
    $login = aws ecr get-login-password
    if ($LASTEXITCODE -ne 0) { throw "ecr get-login-password failed" }
    Invoke-Docker @("login", "--username", "AWS", "--password-stdin", $repo.Split("/")[0]) -Stdin $login
    Invoke-Docker @("build", "--platform", "linux/amd64", "-f", "$Root/backend/Dockerfile", "-t", "${repo}:$tag", "$Root")
    Invoke-Docker @("push", "${repo}:$tag")
}

function Step-Secrets {
    # The secret must hold the API keys before the API's first task starts.
    Invoke-Checked { terraform -chdir="$TfFull" apply -input=false -auto-approve "-target=module.secrets" "-var=image_tag=$tag" } "apply secrets"
    & "$PSScriptRoot/put-secrets.ps1"
}

function Step-Infra {
    Invoke-Checked { terraform -chdir="$TfFull" apply -input=false @approve "-var=image_tag=$tag" } "terraform apply"
}

function Step-Web {
    Push-Location "$Root/frontend"
    try {
        Invoke-Checked { npm ci --no-audit --no-fund } "npm ci"
        Invoke-Checked { npm run build } "npm run build"
    } finally { Pop-Location }
    $site = Get-TfOutput $TfFull "site_bucket"
    # config.json is owned by Terraform: never delete or overwrite it from here.
    Invoke-Checked { aws s3 sync "$Root/frontend/dist" "s3://$site" --delete --exclude config.json --only-show-errors } "s3 sync"
    $dist = Get-TfOutput $TfFull "distribution_id"
    Invoke-Checked { aws cloudfront create-invalidation --distribution-id $dist --paths "/*" | Out-Null } "invalidation"
}

function Step-Wait {
    $cluster = Get-TfOutput $TfFull "cluster_name"
    $service = Get-TfOutput $TfFull "service_name"
    # The CLI waiter gives up after 10 minutes; a first deploy (image pull + health checks) can
    # take longer, so wait in rounds, up to 30 minutes.
    for ($round = 1; $round -le 3; $round++) {
        aws ecs wait services-stable --cluster $cluster --services $service
        if ($LASTEXITCODE -eq 0) { return }
        Write-Host "  service not stable yet (round $round of 3)"
    }
    throw "ECS service $service did not become stable in 30 minutes"
}

$steps = [ordered]@{
    registry = { Step-Registry }; image = { Step-Image }; secrets = { Step-Secrets }
    infra = { Step-Infra }; web = { Step-Web }; wait = { Step-Wait }; seed = { & "$PSScriptRoot/seed.ps1" }
}
$run = @(if ($Step -eq "all") { $steps.Keys | Where-Object { -not ($NoSeed -and $_ -eq "seed") } } else { $Step })
$i = 0
foreach ($name in $run) {
    $i++
    Write-Host "[$i/$($run.Count)] $name (image tag $tag)"
    & $steps[$name]
}
if ($Step -eq "all" -or $Step -eq "seed") {
    Write-Host "`nDeployed: $(Get-TfOutput $TfFull 'app_url')"
    Write-Host "Add yourself:  ./scripts/aws/add-user.ps1 -Email you@example.com -Editor"
    Write-Host "Check it:      ./scripts/aws/smoke.ps1 -Ui"
    Write-Host "When done:     ./scripts/aws/destroy.ps1"
}
