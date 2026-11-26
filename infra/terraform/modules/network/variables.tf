variable "name" {
  type = string
}

variable "region" {
  type = string
}

variable "cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "interface_endpoints" {
  description = "Interface endpoints in the private subnets (each ~USD 0.01/h per AZ)."
  type        = list(string)
  default     = ["bedrock-runtime"]
}
