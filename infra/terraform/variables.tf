variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "desired_count" {
  type    = number
  default = 2
}

variable "database_url" {
  description = "SQLAlchemy URL of the PostgreSQL database (e.g. Amazon RDS)"
  type        = string
  sensitive   = true
}

variable "jwt_secret_arn" {
  description = "ARN of the Secrets Manager secret holding JWT_SECRET"
  type        = string
}
