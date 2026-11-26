# RDS PostgreSQL 16 with pgvector. RDS ships the `vector` extension; the app's startup (and
# scripts/migrate.py) runs CREATE EXTENSION, so no custom parameter group is needed.
# The master password is generated and rotated by RDS in Secrets Manager
# (`manage_master_user_password`): it never appears in Terraform state or variables.
# Demo settings: single-AZ, smallest Graviton class, no final snapshot - `destroy` leaves nothing.

resource "aws_db_subnet_group" "this" {
  name       = var.name
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "db" {
  name        = "${var.name}-db"
  description = "PostgreSQL from the API tasks only"
  vpc_id      = var.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "from_app" {
  for_each                     = var.client_security_groups # static keys, IDs known at apply
  security_group_id            = aws_security_group.db.id
  referenced_security_group_id = each.value
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  description                  = "PostgreSQL from the app"
}

resource "aws_db_parameter_group" "this" {
  name   = var.name
  family = "postgres16"
  parameter {
    name  = "rds.force_ssl"
    value = "1" # the app connects with sslmode=require
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "1000" # log queries slower than 1 s
  }
}

resource "aws_db_instance" "this" {
  #checkov:skip=CKV_AWS_157:Demo stack - single-AZ halves the cost; Multi-AZ is a one-line change for production
  #checkov:skip=CKV_AWS_293:deploy -> demo -> destroy; deletion protection would block make destroy
  #checkov:skip=CKV_AWS_118:Enhanced monitoring adds per-instance cost; CloudWatch basic metrics + postgresql logs cover a demo
  #checkov:skip=CKV_AWS_353:Performance Insights not needed for a demo-sized database
  identifier     = var.name
  engine         = "postgres"
  engine_version = var.engine_version
  instance_class = var.instance_class

  allocated_storage     = 20
  max_allocated_storage = 50
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name                             = var.db_name
  username                            = var.username
  manage_master_user_password         = true
  iam_database_authentication_enabled = true # available for future per-role access

  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.db.id]
  parameter_group_name   = aws_db_parameter_group.this.name
  publicly_accessible    = false
  multi_az               = false

  backup_retention_period         = 1
  auto_minor_version_upgrade      = true
  copy_tags_to_snapshot           = true
  enabled_cloudwatch_logs_exports = ["postgresql"]
  performance_insights_enabled    = false

  # deploy -> demo -> destroy: nothing kept after destroy
  deletion_protection      = false
  skip_final_snapshot      = true
  delete_automated_backups = true
  apply_immediately        = true
}
