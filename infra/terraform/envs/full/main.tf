# The whole ContractReview stack for a demo: `make deploy` creates it, `make destroy` removes it.
#
#   Browser -HTTPS-> CloudFront --/------> S3 (React app + config.json)
#                               --/api/*-> ALB -> ECS Fargate (FastAPI) -> RDS PostgreSQL + pgvector
#                                                                       -> S3 (contract files)
#                                                                       -> Bedrock (Titan, Claude fallback)
#                                                                       -> Anthropic API (via NAT)
#   Sign-in: Cognito hosted UI; the API checks every request's ID token.

data "aws_caller_identity" "current" {}

locals {
  name       = var.project
  account_id = data.aws_caller_identity.current.account_id
  # Unique, readable bucket names without hard-coding the account anywhere in the repo.
  suffix = substr(sha256(local.account_id), 0, 8)
  image  = "${aws_ecr_repository.api.repository_url}:${var.image_tag}"
}

resource "random_password" "origin_verify" {
  length  = 40
  special = false
}

# ---------------------------------------------------------------------- image registry
resource "aws_ecr_repository" "api" {
  #checkov:skip=CKV_AWS_136:AES256 at rest; a customer-managed KMS key would outlive destroy (7+ day deletion window)
  name                 = "${local.name}-api"
  image_tag_mutability = "IMMUTABLE" # tags are git SHAs; a tag always means one build
  force_delete         = true        # destroy removes the images too
  image_scanning_configuration {
    scan_on_push = true
  }
  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "api" {
  repository = aws_ecr_repository.api.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 5 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 5 }
      action       = { type = "expire" }
    }]
  })
}

# ---------------------------------------------------------------------- modules
module "network" {
  source = "../../modules/network"
  name   = local.name
  region = var.region
}

module "secrets" {
  source = "../../modules/secrets"
  name   = local.name
}

module "storage" {
  source      = "../../modules/storage"
  bucket_name = "${local.name}-docs-${local.suffix}"
}

module "database" {
  source                 = "../../modules/database"
  name                   = local.name
  vpc_id                 = module.network.vpc_id
  subnet_ids             = module.network.private_subnet_ids
  client_security_groups = { api = module.ecs.app_security_group_id }
  instance_class         = var.db_instance_class
}

module "iam" {
  source          = "../../modules/iam"
  name            = local.name
  region          = var.region
  account_id      = local.account_id
  app_secret_arn  = module.secrets.app_secret_arn
  db_secret_arn   = module.database.master_secret_arn
  docs_bucket_arn = module.storage.bucket_arn
}

module "frontend" {
  source               = "../../modules/frontend"
  name                 = local.name
  bucket_name          = "${local.name}-web-${local.suffix}"
  alb_dns_name         = module.ecs.alb_dns_name
  origin_verify_secret = random_password.origin_verify.result
}

module "auth" {
  source        = "../../modules/auth"
  name          = local.name
  callback_urls = concat(["https://${module.frontend.domain_name}/auth/callback"], var.extra_callback_urls)
  logout_urls   = concat(["https://${module.frontend.domain_name}/"], var.extra_logout_urls)
}

module "ecs" {
  source               = "../../modules/ecs_service"
  name                 = local.name
  region               = var.region
  vpc_id               = module.network.vpc_id
  vpc_cidr             = module.network.vpc_cidr
  public_subnet_ids    = module.network.public_subnet_ids
  private_subnet_ids   = module.network.private_subnet_ids
  image                = local.image
  cpu                  = var.task_cpu
  memory               = var.task_memory
  desired_count        = var.desired_count
  max_count            = var.max_count
  execution_role_arn   = module.iam.execution_role_arn
  task_role_arn        = module.iam.task_role_arn
  origin_verify_secret = random_password.origin_verify.result

  environment = {
    RELEASE = var.image_tag

    # Database: host/name here, username/password injected from the RDS-managed secret
    DB_HOST = module.database.address
    DB_PORT = tostring(module.database.port)
    DB_NAME = module.database.db_name

    # Sign-in
    AUTH_MODE            = "cognito"
    COGNITO_USER_POOL_ID = module.auth.user_pool_id
    COGNITO_CLIENT_ID    = module.auth.client_id
    EDITORS_GROUP        = module.auth.editors_group

    # AWS-native providers
    AWS_REGION          = var.region
    FILE_STORE          = "s3"
    S3_DOCUMENTS_BUCKET = module.storage.bucket
    EMBEDDINGS_PROVIDER = "bedrock"
    EMBEDDING_DIM       = "1024"
    BEDROCK_FALLBACK    = "true"

    # Lawyers' questions come minutes apart: a 1-hour cache beats re-writing it every 5 minutes
    PROMPT_CACHE_TTL = "1h"

    LANGSMITH_TRACING           = tostring(var.langsmith_tracing)
    LANGSMITH_AGENT_ID          = var.langsmith_tracing ? local.name : ""
    LANGSMITH_AGENT_ENVIRONMENT = var.langsmith_tracing ? "production" : ""
  }

  secrets = {
    DB_USER           = "${module.database.master_secret_arn}:username::"
    DB_PASSWORD       = "${module.database.master_secret_arn}:password::"
    ANTHROPIC_API_KEY = "${module.secrets.app_secret_arn}:ANTHROPIC_API_KEY::"
    LANGSMITH_API_KEY = "${module.secrets.app_secret_arn}:LANGSMITH_API_KEY::"
    PII_TOKEN_SECRET  = "${module.secrets.app_secret_arn}:PII_TOKEN_SECRET::"
  }
}

# ---------------------------------------------------------------------- runtime config for the SPA
# The browser reads this at start-up to find its Cognito pool (see frontend/src/auth.ts).
resource "aws_s3_object" "spa_config" {
  bucket        = module.frontend.site_bucket
  key           = "config.json"
  content_type  = "application/json"
  cache_control = "no-store"
  content = jsonencode({
    authority = module.auth.issuer
    clientId  = module.auth.client_id
    domain    = module.auth.hosted_ui_domain
  })
}
