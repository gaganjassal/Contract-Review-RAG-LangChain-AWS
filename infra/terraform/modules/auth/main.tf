# Cognito sign-in for the web app.
#   - users are created by an admin only (no self sign-up): scripts/aws/add-user.ps1
#   - `contract-editors` group: may upload, amend and delete contracts (the API checks it)
#   - public app client (no secret - it runs in the browser) with authorization code + PKCE
#   - Cognito's hosted sign-in page on <prefix>.auth.<region>.amazoncognito.com

data "aws_region" "current" {}

resource "random_id" "domain" {
  byte_length = 3 # the hosted-UI domain prefix must be unique across all of AWS
}

resource "aws_cognito_user_pool" "this" {
  name                     = var.name
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  deletion_protection      = "INACTIVE" # demo stack: destroy must succeed
  mfa_configuration        = "OPTIONAL"

  software_token_mfa_configuration {
    enabled = true
  }

  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 3
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

resource "aws_cognito_user_pool_domain" "this" {
  domain                = "${var.name}-${random_id.domain.hex}"
  user_pool_id          = aws_cognito_user_pool.this.id
  managed_login_version = 1 # the classic hosted UI: no branding resources needed
}

resource "aws_cognito_user_pool_client" "web" {
  name         = "${var.name}-web"
  user_pool_id = aws_cognito_user_pool.this.id

  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = var.callback_urls
  logout_urls                          = var.logout_urls
  # ADMIN_USER_PASSWORD_AUTH is callable only with AWS IAM credentials (AdminInitiateAuth):
  # the post-deploy smoke test signs in a temporary user with it. Browsers use the hosted UI.
  explicit_auth_flows = ["ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH", "ALLOW_ADMIN_USER_PASSWORD_AUTH"]

  id_token_validity      = 60
  access_token_validity  = 60
  refresh_token_validity = 12
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }

  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
}

resource "aws_cognito_user_group" "editors" {
  name         = var.editors_group
  user_pool_id = aws_cognito_user_pool.this.id
  description  = "May upload, amend and delete contracts"
}
