variable "name" {
  type = string
}

variable "callback_urls" {
  description = "Where Cognito may send users after sign-in (https://<app>/auth/callback)."
  type        = list(string)
}

variable "logout_urls" {
  type = list(string)
}

variable "editors_group" {
  type    = string
  default = "contract-editors"
}
