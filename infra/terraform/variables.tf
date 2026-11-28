variable "region" {
  description = "AWS region."
  type        = string
  default     = "us-west-2"
}

variable "project" {
  description = "Name prefix for every resource."
  type        = string
  default     = "gameday"
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "production"
}

variable "github_repo" {
  description = "GitHub repository (owner/name) allowed to deploy via OIDC."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repo))
    error_message = "github_repo must look like owner/name."
  }
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "public_subnet_count" {
  description = "Public subnets across AZs (room for an ALB later)."
  type        = number
  default     = 2
}

variable "instance_type" {
  type    = string
  default = "t3.micro"
}

variable "root_volume_gb" {
  type    = number
  default = 20
}

variable "allowed_http_cidrs" {
  description = "CIDRs allowed to reach the service on port 80."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "container_port" {
  type    = number
  default = 8080
}

variable "alarm_email" {
  description = "Email for alarm notifications (empty = no subscription)."
  type        = string
  default     = ""
}

variable "log_retention_days" {
  type    = number
  default = 14
}

variable "ecr_keep_images" {
  description = "Tagged images kept in ECR; older ones expire. Rollback targets must be within this window."
  type        = number
  default     = 30
}

variable "chaos_enabled" {
  description = "Expose the /chaos endpoints (token-protected) for GameDay exercises."
  type        = bool
  default     = true
}

variable "watchdog_restart_limit" {
  description = "Restarts the watchdog attempts before rolling back to the previous image."
  type        = number
  default     = 2
}
