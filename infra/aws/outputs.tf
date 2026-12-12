output "public_ip" {
  description = "Elastic IP. Point domain_name's A record here if you did not set route53_zone_id."
  value       = aws_eip.server.public_ip
}

output "server_url" {
  description = "SERVER_URL for the device's secrets.h (no /api: the firmware adds it)."
  value       = "https://${var.domain_name}"
}

output "api_base_url" {
  description = "Base of the REST API, e.g. <api_base_url>light."
  value       = "https://${var.domain_name}/api/"
}

output "instance_id" {
  description = "For SSM Session Manager: aws ssm start-session --target <instance_id>"
  value       = aws_instance.server.id
}

output "web_bucket" {
  description = "GitHub repository variable WEB_BUCKET: where the deploy workflows upload web/ and the server."
  value       = aws_s3_bucket.web.bucket
}

output "deploy_role_arn" {
  description = "GitHub repository variable AWS_DEPLOY_ROLE_ARN: the role the deploy workflows assume."
  value       = aws_iam_role.deploy_web.arn
}

output "region" {
  description = "GitHub repository variable AWS_REGION: the region the deploy workflow signs in to."
  value       = var.region
}

output "sync_web_document" {
  description = "GitHub repository variable SYNC_WEB_DOCUMENT: the SSM document the web deploy runs."
  value       = aws_ssm_document.sync_web.name
}

output "sync_server_document" {
  description = "GitHub repository variable SYNC_SERVER_DOCUMENT: the SSM document the server deploy runs."
  value       = aws_ssm_document.sync_server.name
}
