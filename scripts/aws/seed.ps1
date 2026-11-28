<#
.SYNOPSIS
  Run the one-off migration task: create the schema and (unless -SchemaOnly) load the sample
  library. Same image, settings and secrets as the API, inside the VPC.
#>
param([switch]$SchemaOnly)
. "$PSScriptRoot/common.ps1"

$cluster = Get-TfOutput $TfFull "cluster_name"
$family = Get-TfOutput $TfFull "task_definition_family"
$subnets = (terraform -chdir="$TfFull" output -json private_subnet_ids | ConvertFrom-Json) -join ","
$sg = Get-TfOutput $TfFull "app_security_group_id"

$command = if ($SchemaOnly) { '["python","scripts/migrate.py"]' } else { '["python","scripts/migrate.py","--seed"]' }
$overrides = "{`"containerOverrides`":[{`"name`":`"api`",`"command`":$command}]}"
$network = "awsvpcConfiguration={subnets=[$subnets],securityGroups=[$sg],assignPublicIp=DISABLED}"

$arn = aws ecs run-task --cluster $cluster --task-definition $family --launch-type FARGATE `
    --network-configuration $network --overrides $overrides --query "tasks[0].taskArn" --output text
if ($LASTEXITCODE -ne 0 -or -not $arn -or $arn -eq "None") { throw "run-task failed" }
Write-Host "migration task started; waiting (embedding the library takes a few minutes)..."
# The CLI waiter gives up after 10 minutes; seeding can take longer, so wait in rounds (40 min).
for ($round = 1; $round -le 4; $round++) {
    aws ecs wait tasks-stopped --cluster $cluster --tasks $arn
    if ($LASTEXITCODE -eq 0) { break }
    $status = aws ecs describe-tasks --cluster $cluster --tasks $arn --query "tasks[0].lastStatus" --output text
    if ($status -eq "STOPPED") { break }
    if ($round -eq 4) { throw "migration task still $status after 40 minutes" }
    Write-Host "  task still $status (round $round of 4), waiting again..."
}
$code = aws ecs describe-tasks --cluster $cluster --tasks $arn --query "tasks[0].containers[0].exitCode" --output text
if ($code -ne "0") {
    throw "migration task exited with $code - see CloudWatch log group $(Get-TfOutput $TfFull 'log_group')"
}
Write-Host "migration task finished OK"
