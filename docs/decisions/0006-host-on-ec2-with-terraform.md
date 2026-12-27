# 0006: Host the server on one EC2 instance, managed with Terraform

Date: 2026-12-08. Status: accepted.

## Context
The server must be always on and reachable over HTTPS from the device. It is one stdlib
Python process with a SQLite file ([0004](0004-stdlib-python-server.md)), serving one
device and one scheduler.

Alternatives considered:
- Lightsail: same server shape, cheaper and simpler, but less standard AWS networking.
- Lambda with DynamoDB: near-zero cost, but needs a rewrite (SQLite on local disk does
  not work there) and gives up 0004.
- Cloudflare Tunnel from a home machine: free, but needs an always-on machine at home.

## Decision
Run the server unchanged on a `t4g.micro` EC2 instance (Fedora 45 Cloud, arm64), behind
Caddy for HTTPS with a Let's Encrypt certificate. Describe everything in Terraform in
`infra/aws/` (moved to lab-infra, see
[0013](0013-infrastructure-in-lab-infra.md)). Details: [../deploy-aws.md](../deploy-aws.md).

- The database and Caddy's certificates live on a separate EBS volume with daily
  snapshots, so the instance can be replaced freely.
- Tokens live in SSM Parameter Store and are read at server start, never written to
  Terraform state or user data.
- No SSH; Session Manager only.

## Consequences
- No server code changes; the API contract is unchanged.
- A server code change is deployed by replacing the instance (a few minutes offline).
- Costs more per month than Lightsail or Lambda once free-tier credits run out.
- A domain name is required.

## Operating system
Chosen 2026-12-08, after Ubuntu 24.04 and then RHEL 10 were tried the same day:
- Fedora was asked for as the upstream of RHEL 10. RHEL 10 branched from Fedora 40, which
  reached end of life on 2025-05-13 and has no current EC2 image, so the server uses the
  newest stable release, Fedora 45. RHEL itself was dropped because its subscription is
  billed hourly on top of the instance.
- Each Fedora release is supported for about 13 months, so the server must move to a new
  release about once a year (`fedora_version` in Terraform, then replace the instance).
- The SSM agent is not in Fedora's image; the boot script installs AWS's RPM, which AWS
  does not list as supported on Fedora.
