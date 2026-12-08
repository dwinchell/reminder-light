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
Run the server unchanged on a `t4g.micro` EC2 instance (Ubuntu 24.04, arm64), behind
Caddy for HTTPS with a Let's Encrypt certificate. Describe everything in Terraform in
`infra/aws/`. Details: [../deploy-aws.md](../deploy-aws.md).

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
