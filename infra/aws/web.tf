# ---------------------------------------------------------------------------
# Code delivery (docs/deploy-aws.md, "Deploying code"). Terraform creates only
# the places and permissions. The code itself is deployed by
# .github/workflows/deploy-web.yml (web/ under web/) and deploy-server.yml (the
# server under server/): each uploads to the bucket, then asks the instance
# (through SSM) to pull it. No AWS keys are stored in GitHub: the
# workflow signs in with GitHub's OIDC token, and only this repo's main branch
# may assume the deploy role.
# ---------------------------------------------------------------------------

locals {
  web_bucket       = "${var.name}-web-${data.aws_caller_identity.current.account_id}"
  web_prefix       = "web/"
  server_prefix    = "server/"
  deploy_prefixes  = [local.web_prefix, local.server_prefix]
  github_oidc      = "token.actions.githubusercontent.com"
  instance_tag     = var.name # the instance's Name tag; the deploy role may only target it
  github_owner     = split("/", var.github_repository)[0]
  github_repo_name = split("/", var.github_repository)[1]
  oidc_provider_arn = (
    var.create_github_oidc_provider
    ? aws_iam_openid_connect_provider.github[0].arn
    : "arn:aws:iam::${data.aws_caller_identity.current.account_id}:oidc-provider/${local.github_oidc}"
  )
}

resource "aws_s3_bucket" "web" {
  bucket = local.web_bucket
}

resource "aws_s3_bucket_public_access_block" "web" {
  bucket                  = aws_s3_bucket.web.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "web" {
  bucket = aws_s3_bucket.web.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Versioning keeps earlier deploys for 30 days, so a bad deploy can be rolled back
# by restoring the previous object versions.
resource "aws_s3_bucket_versioning" "web" {
  bucket = aws_s3_bucket.web.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "web" {
  bucket = aws_s3_bucket.web.id

  rule {
    id     = "expire-old-deploys"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }

  depends_on = [aws_s3_bucket_versioning.web]
}

# The instance reads the deployed files and server.
resource "aws_iam_role_policy" "read_web" {
  name = "read-web"
  role = aws_iam_role.instance.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.web.arn
        Condition = { StringLike = { "s3:prefix" = [for p in local.deploy_prefixes : "${p}*"] } }
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = [for p in local.deploy_prefixes : "${aws_s3_bucket.web.arn}/${p}*"]
      },
    ]
  })
}

# An AWS account can hold only one OIDC provider for GitHub. If another project
# already created it, set create_github_oidc_provider = false to reuse it.
resource "aws_iam_openid_connect_provider" "github" {
  count = var.create_github_oidc_provider ? 1 : 0

  url            = "https://${local.github_oidc}"
  client_id_list = ["sts.amazonaws.com"]
  # AWS verifies GitHub's certificate itself; the provider still asks for a value.
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

resource "aws_iam_role" "deploy_web" {
  name = "${var.name}-deploy-web"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.oidc_provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.github_oidc}:aud" = "sts.amazonaws.com"
          # Repositories created or renamed since 2026-07-15 get a sub with numeric ids
          # (repo:owner@<owner id>/name@<repo id>:...); older ones keep the plain form.
          # Accept both, each pinned exactly to this repo's main branch.
          "${local.github_oidc}:sub" = [
            "repo:${var.github_repository}:ref:refs/heads/main",
            "repo:${local.github_owner}@${var.github_owner_id}/${local.github_repo_name}@${var.github_repository_id}:ref:refs/heads/main",
          ]
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "deploy_web" {
  name = "deploy-web"
  role = aws_iam_role.deploy_web.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "ListDeployFiles"
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.web.arn
        Condition = { StringLike = { "s3:prefix" = [for p in local.deploy_prefixes : "${p}*"] } }
      },
      {
        Sid      = "WriteDeployFiles"
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:DeleteObject"]
        Resource = [for p in local.deploy_prefixes : "${aws_s3_bucket.web.arn}/${p}*"]
      },
      {
        Sid      = "FindServer"
        Effect   = "Allow"
        Action   = "ec2:DescribeInstances"
        Resource = "*"
      },
      {
        # Run the pull scripts, only on the instance tagged as this server.
        Sid      = "RunOnServer"
        Effect   = "Allow"
        Action   = "ssm:SendCommand"
        Resource = "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:instance/*"
        Condition = {
          StringEquals = { "ssm:resourceTag/Name" = local.instance_tag }
        }
      },
      {
        Sid      = "RunShellScriptDocument"
        Effect   = "Allow"
        Action   = "ssm:SendCommand"
        Resource = "arn:aws:ssm:${var.region}::document/AWS-RunShellScript"
      },
      {
        Sid      = "ReadCommandResult"
        Effect   = "Allow"
        Action   = ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations"]
        Resource = "*"
      },
    ]
  })
}
