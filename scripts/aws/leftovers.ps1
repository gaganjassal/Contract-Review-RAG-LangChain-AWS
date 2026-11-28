<#
.SYNOPSIS
  List anything from the "full" stack that still exists (should be nothing after destroy).
.DESCRIPTION
  Two independent checks:
   1. the tag index: every resource Terraform created carries Project=contractreview, Stack=full
   2. direct queries for the expensive-if-forgotten resources (NAT, Elastic IP, RDS, ALB, ECS,
      CloudFront), which don't depend on tags or on the index being up to date
  The tag index can list a just-deleted resource for a few minutes; re-run if only that fails.
#>
param([string]$Project = "contractreview")
. "$PSScriptRoot/common.ps1"
$left = @()

$tagged = aws resourcegroupstaggingapi get-resources `
    --tag-filters "Key=Project,Values=$Project" "Key=Stack,Values=full" `
    --query "ResourceTagMappingList[].ResourceARN" --output json | ConvertFrom-Json
$left += $tagged | ForEach-Object { "tagged: $_" }

$nat = aws ec2 describe-nat-gateways --filter "Name=tag:Project,Values=$Project" "Name=state,Values=pending,available,deleting" --query "NatGateways[].NatGatewayId" --output json | ConvertFrom-Json
$left += $nat | ForEach-Object { "NAT gateway: $_" }
$eip = aws ec2 describe-addresses --filters "Name=tag:Project,Values=$Project" --query "Addresses[].AllocationId" --output json | ConvertFrom-Json
$left += $eip | ForEach-Object { "Elastic IP: $_" }
$rds = aws rds describe-db-instances --query "DBInstances[?DBInstanceIdentifier=='$Project'].DBInstanceIdentifier" --output json | ConvertFrom-Json
$left += $rds | ForEach-Object { "RDS: $_" }
$alb = aws elbv2 describe-load-balancers --query "LoadBalancers[?LoadBalancerName=='$Project'].LoadBalancerName" --output json 2>$null | ConvertFrom-Json
$left += $alb | ForEach-Object { "ALB: $_" }
$ecs = aws ecs describe-clusters --clusters $Project --query "clusters[?status=='ACTIVE'].clusterName" --output json | ConvertFrom-Json
$left += $ecs | ForEach-Object { "ECS cluster: $_" }
$cf = aws cloudfront list-distributions --query "DistributionList.Items[?Comment=='$Project'].Id" --output json | ConvertFrom-Json
$left += $cf | ForEach-Object { "CloudFront: $_" }

if ($left.Count -eq 0) {
    Write-Host "Nothing left from the '$Project' full stack."
} else {
    $left | ForEach-Object { Write-Host "  still there - $_" }
    throw "$($left.Count) resource(s) left"
}
