<#
.SYNOPSIS
  List anything from the "full" stack that still exists (should be nothing after destroy).
.DESCRIPTION
  Direct queries decide the result: everything that costs money while it exists (NAT gateway,
  Elastic IP, VPC endpoints, RDS, ALB, ECS, CloudFront) plus the rest of the stack's top-level
  resources (VPC, Cognito pool, secret, ECR repository, S3 buckets other than the state bucket).
  Deleted NAT gateways and inactive ECS clusters/task definitions are ignored: AWS keeps their
  records for a while and they cost nothing.
  The tag index is printed as a hint only: it keeps listing deleted resources for a while, so it
  can't prove anything is left.
#>
param([string]$Project = "contractreview")
. "$PSScriptRoot/common.ps1"

function Get-Found([scriptblock]$Query) {
    # The CLI prints `null` when a list is absent (e.g. no CloudFront distributions at all), and
    # piping $null into ForEach-Object runs once, so drop empty values before counting.
    @(& $Query 2>$null | ConvertFrom-Json) | Where-Object { $_ }
}

$left = @()
$checks = [ordered]@{
    "NAT gateway"    = { aws ec2 describe-nat-gateways --filter "Name=tag:Project,Values=$Project" "Name=state,Values=pending,available,deleting" --query "NatGateways[].NatGatewayId" --output json }
    "Elastic IP"     = { aws ec2 describe-addresses --filters "Name=tag:Project,Values=$Project" --query "Addresses[].AllocationId" --output json }
    "VPC endpoint"   = { aws ec2 describe-vpc-endpoints --filters "Name=tag:Project,Values=$Project" --query "VpcEndpoints[?State!='deleted'].VpcEndpointId" --output json }
    "VPC"            = { aws ec2 describe-vpcs --filters "Name=tag:Project,Values=$Project" --query "Vpcs[].VpcId" --output json }
    "RDS"            = { aws rds describe-db-instances --query "DBInstances[?DBInstanceIdentifier=='$Project'].DBInstanceIdentifier" --output json }
    "ALB"            = { aws elbv2 describe-load-balancers --query "LoadBalancers[?LoadBalancerName=='$Project'].LoadBalancerName" --output json }
    "ECS cluster"    = { aws ecs describe-clusters --clusters $Project --query "clusters[?status=='ACTIVE'].clusterName" --output json }
    "CloudFront"     = { aws cloudfront list-distributions --query "DistributionList.Items[?Comment=='$Project'].Id" --output json }
    "Cognito pool"   = { aws cognito-idp list-user-pools --max-results 60 --query "UserPools[?starts_with(Name, '$Project')].Name" --output json }
    "Secret"         = { aws secretsmanager list-secrets --query "SecretList[?starts_with(Name, '$Project/')].Name" --output json }
    "ECR repository" = { aws ecr describe-repositories --query "repositories[?starts_with(repositoryName, '$Project')].repositoryName" --output json }
    "S3 bucket"      = { aws s3api list-buckets --query "Buckets[?starts_with(Name, '$Project') && !contains(Name, 'tfstate')].Name" --output json }
}
foreach ($kind in $checks.Keys) {
    $left += Get-Found $checks[$kind] | ForEach-Object { "${kind}: $_" }
}

$tagged = Get-Found {
    aws resourcegroupstaggingapi get-resources --tag-filters "Key=Project,Values=$Project" "Key=Stack,Values=full" `
        --query "ResourceTagMappingList[].ResourceARN" --output json
}
if ($tagged) {
    Write-Host "Tag index still lists $(@($tagged).Count) ARN(s); it lags behind deletions, so this is a hint only."
}

if ($left.Count -eq 0) {
    Write-Host "Nothing left from the '$Project' full stack."
} else {
    $left | ForEach-Object { Write-Host "  still there - $_" }
    throw "$($left.Count) resource(s) left"
}
