# 0012: Limit what a deploy can run on the server

Date: 2026-12-11. Status: accepted, not yet applied.

## Context
A security review of the deployment code ([0010](0010-deploy-web-app-with-github-actions.md),
[0011](0011-deploy-server-with-github-actions.md)) found that the deploy role could send
`AWS-RunShellScript` with any command to the server, which runs it as root. Any workflow
running on `main` could assume the role, with no human approval. So anyone who could get
a commit or a workflow file onto `main` controlled the server.

## Decision
- Two SSM documents, `reminder-light-sync-web` and `reminder-light-sync-server`, each run
  one fixed script and take no parameters. The deploy role may send only these two
  documents, still only to the instance tagged as this server.
- The deploy role trusts only jobs in the GitHub environment `production` (OIDC subject
  `repo:...:environment:production`, in both the plain and the numeric-id forms). Both
  deploy jobs run in that environment. The environment allows only `main` and needs
  Dillon's approval before each deploy.
- Workflow actions are pinned to full commit SHAs, with the tag in a comment.
- The web sync script skips any S3 key that would land outside the web folder.

## Consequences
- A deploy can still change the server code (which runs as the unprivileged `reminder`
  user) and the web app, but it can no longer run other commands on the instance.
- Every deploy waits for an approval in GitHub (Actions, the run, Review deployments).
- Updating an action means changing its SHA by hand.
