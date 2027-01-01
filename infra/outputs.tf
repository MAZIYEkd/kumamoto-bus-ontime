output "site_url" {
  value = "https://${aws_cloudfront_distribution.site.domain_name}"
}

output "data_bucket" {
  value = aws_s3_bucket.data.id
}
