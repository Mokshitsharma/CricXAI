variable "aws_region" {
  type        = string
  description = "AWS region for resources"
  default     = "ap-south-1" # Mumbai (low latency for cricket viewers)
}

variable "project_name" {
  type        = string
  description = "Resource prefix"
  default     = "cricxai"
}

variable "environment" {
  type        = string
  description = "Environment name"
  default     = "production"
}
