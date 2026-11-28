output "app_url" {
  value = "https://${module.frontend.domain_name}"
}

output "ecr_repository_url" {
  value = aws_ecr_repository.api.repository_url
}

output "site_bucket" {
  value = module.frontend.site_bucket
}

output "distribution_id" {
  value = module.frontend.distribution_id
}

output "app_secret_name" {
  value = module.secrets.app_secret_name
}

output "cluster_name" {
  value = module.ecs.cluster_name
}

output "service_name" {
  value = module.ecs.service_name
}

output "task_definition_family" {
  value = module.ecs.task_definition_family
}

output "private_subnet_ids" {
  value = module.network.private_subnet_ids
}

output "app_security_group_id" {
  value = module.ecs.app_security_group_id
}

output "user_pool_id" {
  value = module.auth.user_pool_id
}

output "editors_group" {
  value = module.auth.editors_group
}

output "web_client_id" {
  value = module.auth.client_id
}

output "alb_dns_name" {
  description = "Only for the smoke test's 'direct access is refused' check."
  value       = module.ecs.alb_dns_name
}

output "log_group" {
  value = module.ecs.log_group
}
