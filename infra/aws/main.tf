data "aws_caller_identity" "current" {}

# Latest Fedora Cloud image of var.fedora_version for arm64, published by the Fedora
# Project (account 125523088429). Python 3, Caddy and boto3 come from Fedora's own
# repositories. The SSM agent is not preinstalled, so the boot script installs it.
data "aws_ami" "fedora" {
  most_recent = true
  owners      = ["125523088429"]

  filter {
    name   = "name"
    values = ["Fedora-Cloud-Base-AmazonEC2.aarch64-${var.fedora_version}-*"]
  }

  filter {
    name   = "architecture"
    values = ["arm64"]
  }
}

locals {
  token_parameter_arns = [
    for p in [var.admin_token_parameter, var.enrollment_token_parameter, var.app_password_parameter] :
    "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter/${trimprefix(p, "/")}"
  ]

  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    region                     = var.region
    domain_name                = var.domain_name
    acme_email                 = var.acme_email
    data_volume_id             = aws_ebs_volume.data.id
    admin_token_parameter      = var.admin_token_parameter
    enrollment_token_parameter = var.enrollment_token_parameter
    app_password_parameter     = var.app_password_parameter
    web_bucket                 = local.web_bucket
    # The server is copied into the instance at boot. Changing it replaces the instance
    # (user_data_replace_on_change); the data volume and Elastic IP carry over.
    server_py_b64gz = base64gzip(file("${path.module}/../../server/reminder_server.py"))
  })
}

# ---------------------------------------------------------------------------
# IAM: Session Manager access, plus read access to the three secret parameters only.
# ---------------------------------------------------------------------------

resource "aws_iam_role" "instance" {
  name = "${var.name}-instance"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# SecureStrings encrypted with the AWS managed key (alias/aws/ssm) need no extra KMS
# permission. If you use a customer managed key, add kms:Decrypt on it here.
resource "aws_iam_role_policy" "read_tokens" {
  name = "read-tokens"
  role = aws_iam_role.instance.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "ssm:GetParameter"
      Resource = local.token_parameter_arns
    }]
  })
}

resource "aws_iam_instance_profile" "instance" {
  name = "${var.name}-instance"
  role = aws_iam_role.instance.name
}

# ---------------------------------------------------------------------------
# Data volume: survives instance replacement. Holds the SQLite database and Caddy's
# certificates (so a new instance does not request a new certificate).
# ---------------------------------------------------------------------------

resource "aws_ebs_volume" "data" {
  availability_zone = local.az
  size              = var.data_volume_size_gb
  type              = "gp3"
  encrypted         = true

  tags = {
    Name   = "${var.name}-data"
    Backup = var.name # matched by the snapshot policy in backup.tf
  }

  lifecycle {
    prevent_destroy = true
  }
}

# ---------------------------------------------------------------------------
# Instance
# ---------------------------------------------------------------------------

resource "aws_instance" "server" {
  ami                    = data.aws_ami.fedora.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.web.id]
  iam_instance_profile   = aws_iam_instance_profile.instance.name

  # cloud-init accepts gzip-compressed user data; compressing keeps it well under the
  # 16 KB limit.
  user_data_base64            = base64gzip(local.user_data)
  user_data_replace_on_change = true

  metadata_options {
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 8
    encrypted   = true
  }

  tags = { Name = var.name }

  lifecycle {
    # A new Fedora AMI should not replace the server on every apply. Security updates
    # arrive through dnf5-automatic; move to a new AMI (or Fedora release) with
    # terraform apply -replace=aws_instance.server
    ignore_changes = [ami]
  }
}

resource "aws_volume_attachment" "data" {
  device_name                    = "/dev/sdf" # appears as an NVMe device; the boot script finds it by volume id
  volume_id                      = aws_ebs_volume.data.id
  instance_id                    = aws_instance.server.id
  stop_instance_before_detaching = true
}

# Stable public address for DNS. Survives instance replacement.
resource "aws_eip" "server" {
  domain   = "vpc"
  instance = aws_instance.server.id

  tags = { Name = var.name }

  depends_on = [aws_internet_gateway.main]
}

resource "aws_route53_record" "server" {
  count = var.route53_zone_id == "" ? 0 : 1

  zone_id = var.route53_zone_id
  name    = var.domain_name
  type    = "A"
  ttl     = 300
  records = [aws_eip.server.public_ip]
}
