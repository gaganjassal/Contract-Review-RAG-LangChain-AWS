output "user_pool_id" {
  value = aws_cognito_user_pool.this.id
}

output "client_id" {
  value = aws_cognito_user_pool_client.web.id
}

output "issuer" {
  description = "OIDC authority for the browser and the API's token check."
  value       = "https://${aws_cognito_user_pool.this.endpoint}"
}

output "hosted_ui_domain" {
  value = "https://${aws_cognito_user_pool_domain.this.domain}.auth.${data.aws_region.current.region}.amazoncognito.com"
}

output "editors_group" {
  value = aws_cognito_user_group.editors.name
}
