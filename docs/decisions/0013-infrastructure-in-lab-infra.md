# 0013: Keep the infrastructure in lab-infra

Status: accepted when this change merges (written 2026-12-27).

## Context
Other projects need infrastructure too, deployed together with this one or on their own.

## Decision
The Terraform that was in `infra/aws/` (decision 0006) lives in the private repository
`dwinchell/lab-infra`, one stack per project. This repository keeps the code and the
workflows that deploy it.

## Consequences
- The deploy role's permissions are changed in lab-infra, not here.
- The GitHub OIDC provider belongs to lab-infra's account stack.
- Renaming the SSM documents, the instance or the workflows' `production` environment
  needs a change in both repositories.
- Readers of this public repository can no longer see how the server is provisioned,
  apart from the git history.
