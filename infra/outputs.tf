output "vpc_id" {
  description = "VPC ID"
  value       = aws_vpc.main.id
}

output "artifacts_bucket" {
  description = "S3 bucket storing LightGBM models and Parquet tables"
  value       = aws_s3_bucket.artifacts.bucket
}

output "ecr_repository" {
  description = "ECR image repository"
  value       = aws_ecr_repository.api.repository_url
}
