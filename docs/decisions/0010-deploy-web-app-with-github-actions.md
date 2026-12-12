# 0010: Deploy the web app with GitHub Actions, through S3

Date: 2026-12-09. Status: accepted, not yet run.

## Context
The server code reaches the instance inside its user data, which Terraform renders
([0006](0006-host-on-ec2-with-terraform.md)). The web app cannot go the same way: EC2
user data is capped at 16 KB and is already about 14 KB compressed. Dillon wants web
files delivered by a pipeline, with Terraform only for infrastructure.

## Decision
- A GitHub Actions workflow tests `web/`, uploads it to a private S3 bucket and asks the
  instance, through SSM Run Command, to pull it. The instance keeps no inbound port
  open beyond 80 and 443, and has no SSH.
- GitHub signs in to AWS with OIDC. The deploy role trusts only this repository's
  `main` branch, may write only the bucket's `web/` prefix, and may run commands only on
  the instance tagged as this server. GitHub gives repositories created since
  2026-07-15 (this one included) an OIDC subject with numeric ids,
  `repo:dwinchell@<owner id>/reminder-light@<repo id>:ref:refs/heads/main`, so the
  role accepts that form and the older `repo:dwinchell/reminder-light:ref:refs/heads/main`.
  (Changed 2026-12-11: the role now trusts the `production` environment instead of the
  branch, and may run only two fixed SSM documents. See
  [0012](0012-limit-what-a-deploy-can-run.md).)
- Terraform creates the bucket, the OIDC provider and the roles, and nothing else for
  the web app.

Considered: serving the app from S3 or CloudFront directly. The API and the app must
share one origin (no CORS, [../api-v2.md](../api-v2.md)), so Caddy serves both.

## Consequences
- A web change is live a minute or two after it reaches `main`, with no instance
  replacement.
- Four repository variables (role ARN, bucket, region, site URL) must be set once after
  `terraform apply`.
- The server code moved to the same pipeline on 2026-12-09:
  [0011](0011-deploy-server-with-github-actions.md).
