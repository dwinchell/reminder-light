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
