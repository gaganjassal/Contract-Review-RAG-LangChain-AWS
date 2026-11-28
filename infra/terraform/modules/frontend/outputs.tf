output "domain_name" {
  description = "The app's public address (https://<this>)."
  value       = aws_cloudfront_distribution.this.domain_name
}

output "distribution_id" {
  value = aws_cloudfront_distribution.this.id
}

output "site_bucket" {
  value = aws_s3_bucket.site.bucket
}
