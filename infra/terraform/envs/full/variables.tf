variable "project" {
  type    = string
  default = "contractreview"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "image_tag" {
  description = "API image tag in ECR (the git SHA the deploy built)."
  type        = string
  default     = "latest-build"
}

variable "task_cpu" {
  type    = number
  default = 1024
}

variable "task_memory" {
  type    = number
  default = 4096
}

variable "desired_count" {
  type    = number
  default = 1
}

variable "max_count" {
  type    = number
  default = 2
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "langsmith_tracing" {
  description = "Send traces to LangSmith (needs LANGSMITH_API_KEY in the app secret)."
  type        = bool
  default     = false
}

variable "extra_callback_urls" {
  description = "Extra sign-in redirect URLs, e.g. http://localhost:5173/auth/callback for local UI work against the deployed pool."
  type        = list(string)
  default     = []
}

variable "extra_logout_urls" {
  type    = list(string)
  default = []
}
