# 0011: Deploy the server with GitHub Actions, like the web app

Date: 2026-12-09. Status: accepted, not yet run.

## Context
The server file reached the instance inside its EC2 user data
([0006](0006-host-on-ec2-with-terraform.md)). With push notifications the server grew
past what fits: the gzipped user data came to about 18 KB, over EC2's 16 KB limit.
Dillon wants Terraform for infrastructure only and code delivered by a pipeline
([0010](0010-deploy-web-app-with-github-actions.md)).

## Decision
- `.github/workflows/deploy-server.yml` runs the server tests, uploads
  `server/reminder_server.py` to the same private bucket under `server/`, and has the
  instance run `/usr/local/bin/reminder-light-sync-server` through SSM. That script
  checks the file is valid Python, installs it and restarts the service only if it
  changed.
- The same deploy role and repository variables as the web app. The role may write only
  the bucket's `web/` and `server/` prefixes.
- The instance runs the script at boot too, so a replaced instance runs the last
  deployed server.

## Consequences
- A server change is live a minute or two after it reaches `main`, with a restart of a
  second or two instead of an instance replacement.
- A brand-new instance has no server until the Server workflow has run once.
- The user data is now about 4 KB compressed, with room to grow.
