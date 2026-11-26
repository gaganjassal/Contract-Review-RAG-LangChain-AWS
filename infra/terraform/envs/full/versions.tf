terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Bucket and key come from backend.hcl (written by Initialize-FullBackend in scripts/aws/common.ps1 from the bootstrap
  # outputs; git-ignored because the bucket name contains the account ID).
  #   terraform init -backend-config=backend.hcl
  backend "s3" {
    use_lockfile = true # S3-native state locking (Terraform >= 1.10): no DynamoDB table
    encrypt      = true
  }
}

provider "aws" {
  region = var.region
  # Every resource carries these: `scripts/aws/leftovers.ps1` uses Project + Stack to prove
  # that destroy left nothing billable behind.
  default_tags {
    tags = {
      Project   = var.project
      Stack     = "full"
      ManagedBy = "terraform"
    }
  }
}
