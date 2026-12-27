# Deploy to AWS

The AWS infrastructure (Terraform and the server's boot script) lives in the private
repository [dwinchell/lab-infra](https://github.com/dwinchell/lab-infra), under
`projects/reminder-light/`. Its README covers the secrets in SSM, applying, operating
the server, restoring data and tearing down. Why it moved:
[decisions/0013-infrastructure-in-lab-infra.md](decisions/0013-infrastructure-in-lab-infra.md).

This repository keeps the application code and the two workflows that deploy it.

## Deploying code

| Workflow | Runs on a push to `main` that changes | Uploads to | Instance script |
|----------|---------------------------------------|------------|-----------------|
| Web app (`deploy-web.yml`) | `web/` | `s3://<web_bucket>/web/` | `reminder-light-sync-web` |
| Server (`deploy-server.yml`) | `server/` | `s3://<web_bucket>/server/reminder_server.py` | `reminder-light-sync-server` |

Both run the unit tests, sign in to AWS through GitHub OIDC in the `production`
environment, upload to S3 and run one fixed script on the instance through SSM. Until
the variable `AWS_DEPLOY_ROLE_ARN` is set, they only run the tests.

## What the workflows need

| Setting | Where |
|---------|-------|
| Environment `production`: deploys from `main` only, with a required reviewer | Settings, Environments |
| Variables `AWS_DEPLOY_ROLE_ARN`, `WEB_BUCKET`, `AWS_REGION`, `SITE_URL` | Settings, Secrets and variables, Actions. Values are outputs of the lab-infra stack |
