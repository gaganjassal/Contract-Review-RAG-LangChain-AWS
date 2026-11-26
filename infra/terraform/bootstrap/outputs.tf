output "state_bucket" {
  description = "Use as the S3 backend bucket for envs/full (scripts write it to envs/full/backend.hcl)."
  value       = aws_s3_bucket.state.bucket
}

output "github_plan_role_arn" {
  description = "Set as the AWS_PLAN_ROLE_ARN secret in GitHub."
  value       = aws_iam_role.plan.arn
}

output "github_deploy_role_arn" {
  description = "Set as the AWS_DEPLOY_ROLE_ARN secret in the GitHub aws-full environment."
  value       = aws_iam_role.deploy.arn
}
