variable "region" {
  description = "AWS region."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Name prefix for every resource."
  type        = string
  default     = "reminder-light"
}

variable "domain_name" {
  description = "DNS name the device uses, e.g. light.example.com. Caddy gets a Let's Encrypt certificate for it."
  type        = string
}

variable "route53_zone_id" {
  description = "Route 53 hosted zone for domain_name. Leave empty to create the A record yourself at your DNS provider."
  type        = string
  default     = ""
}

variable "acme_email" {
  description = "Optional contact email for Let's Encrypt expiry notices."
  type        = string
  default     = ""
}

variable "instance_type" {
  description = "ARM (Graviton) instance type. The AMI lookup is arm64, so keep a 'g' type."
  type        = string
  default     = "t4g.micro"
}

variable "fedora_version" {
  description = "Fedora release for the server. Each release gets security updates for about 13 months; raising this and running terraform apply -replace=aws_instance.server moves to a new release."
  type        = string
  default     = "45"
}

variable "data_volume_size_gb" {
  description = "Size of the persistent data volume (SQLite database and Caddy certificates)."
  type        = number
  default     = 1
}

variable "snapshot_retain_count" {
  description = "Number of daily snapshots of the data volume to keep."
  type        = number
  default     = 7
}

variable "github_repository" {
  description = "GitHub owner/repo whose main branch may deploy the web app (OIDC)."
  type        = string
  default     = "dwinchell/reminder-light"
}

variable "github_owner_id" {
  description = "Numeric id of github_repository's owner, for GitHub's id-based OIDC subject. gh api users/<owner> --jq .id"
  type        = number
  default     = 2573466
}

variable "github_repository_id" {
  description = "Numeric id of github_repository, for GitHub's id-based OIDC subject. gh api repos/<owner>/<repo> --jq .id"
  type        = number
  default     = 1488854254
}

variable "github_environment" {
  description = "GitHub environment the deploy jobs run in. Only jobs in it may assume the deploy role."
  type        = string
  default     = "production"
}

variable "create_github_oidc_provider" {
  description = "Create the account's GitHub OIDC provider. Set false if the account already has one (an account can hold only one per URL)."
  type        = bool
  default     = true
}

variable "admin_token_parameter" {
  description = "SSM Parameter Store name (SecureString) holding ADMIN_TOKEN. Create it before apply."
  type        = string
  default     = "/reminder-light/admin-token"
}

variable "enrollment_token_parameter" {
  description = "SSM Parameter Store name (SecureString) holding ENROLLMENT_TOKEN (shared by all lights for pairing). Create it before apply."
  type        = string
  default     = "/reminder-light/enrollment-token"
}

variable "app_password_parameter" {
  description = "SSM Parameter Store name (SecureString) holding APP_PASSWORD (app login). Create it before apply."
  type        = string
  default     = "/reminder-light/app-password"
}

variable "vapid_key_parameter" {
  description = "SSM Parameter Store name (SecureString) holding VAPID_PRIVATE_KEY (PEM) for push notifications. Optional: without it the server runs with push off."
  type        = string
  default     = "/reminder-light/vapid-private-key"
}
