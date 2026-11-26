variable "name" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "client_security_groups" {
  description = "name => security group ID allowed to connect on 5432 (the API tasks). A map, so the keys are known at plan time."
  type        = map(string)
}

variable "engine_version" {
  description = "Major version only: RDS picks the current default minor version."
  type        = string
  default     = "16"
}

variable "instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_name" {
  type    = string
  default = "contractreview"
}

variable "username" {
  type    = string
  default = "contractreview"
}
