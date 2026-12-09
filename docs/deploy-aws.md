# Deploy the server to AWS (EC2, Terraform)

## What it builds

| Resource | Purpose |
|----------|---------|
| VPC, public subnet, internet gateway | Own network; does not rely on the default VPC |
| Security group | Inbound 80 and 443 only. No SSH: shell access is via SSM Session Manager |
| EC2 `t4g.micro`, Fedora 45 Cloud arm64 | Runs `server/reminder_server.py` (systemd) behind Caddy (HTTPS, Let's Encrypt) |
| EBS data volume (encrypted, gp3) | SQLite database and Caddy certificates. Survives instance replacement |
| Elastic IP | Stable address for DNS |
| Route 53 A record (optional) | Only if `route53_zone_id` is set |
| Data Lifecycle Manager policy | Daily snapshot of the data volume, 7 kept |
| IAM role | Session Manager, plus read access to the three secret parameters only |

The tokens and the app password are not in Terraform. They live in SSM Parameter Store,
and the server reads them at start, so they never reach `terraform.tfstate` or the
instance's disk.

For the server itself (endpoints, configuration), see [server.md](server.md). For costs,
use the AWS pricing calculator; this repo does not record hosting prices.

## Prerequisites

- An AWS account, with the AWS CLI v2 signed in (`aws sts get-caller-identity` works).
- Terraform 1.5 or newer.
- A domain name you control. The device needs a name for HTTPS.
- For shell access: the AWS Session Manager plugin for the CLI.

## 1. Store the secrets

The server needs an admin token, an enrollment token (built into every light's firmware)
and the app password ([server.md](server.md), "Configuration"). Each command generates a
random value and stores it as a SecureString. On Git Bash for
Windows, `MSYS_NO_PATHCONV=1` stops it rewriting the `/reminder-light/...` names into
Windows paths; elsewhere it is harmless.

```bash
MSYS_NO_PATHCONV=1 aws ssm put-parameter --region us-east-1 --name /reminder-light/admin-token --type SecureString --value "$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

```bash
MSYS_NO_PATHCONV=1 aws ssm put-parameter --region us-east-1 --name /reminder-light/enrollment-token --type SecureString --value "$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

```bash
MSYS_NO_PATHCONV=1 aws ssm put-parameter --region us-east-1 --name /reminder-light/app-password --type SecureString --value "$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

Read one back (for the firmware's `secrets.h`, an app login or your scripts):

```bash
MSYS_NO_PATHCONV=1 aws ssm get-parameter --region us-east-1 --name /reminder-light/enrollment-token --with-decryption --query Parameter.Value --output text
```

Moving an existing deployment from the first API ([api.md](api.md)) to the reminders
API: create the enrollment token and app password parameters before `terraform apply`,
or the server cannot start. The old `/reminder-light/device-token` parameter is no
longer read; delete it once no light uses it.

Use the same region as `region` in `terraform.tfvars`.

## 2. Configure

```bash
cd infra/aws && cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars`: set `domain_name` (a subdomain such as `light.example.com`), and
`route53_zone_id` if the parent domain is in Route 53. `terraform.tfvars` is gitignored;
it holds your server name. Find the zone id with:

```bash
aws route53 list-hosted-zones-by-name --dns-name example.com --max-items 1 --query "HostedZones[0].Id" --output text
```

Use the part after `/hostedzone/`. Terraform then creates the subdomain's A record in that
zone; the zone's other records are not touched.

Caddy serves the REST API under `https://<domain_name>/api/` and the web app
([web-app.md](web-app.md)) at every other path. The web app's files are not deployed by
Terraform; see "Web app" below.

## 3. Apply

```bash
terraform init
```

Terraform runs on your machine but calls the AWS API, so the AWS provider needs your
AWS credentials. Signing in with `aws login` is not enough on its own: the provider
version pinned in `versions.tf` (5.x) does not read the `login_session` that `aws login`
writes, and fails with "No valid credential sources found". Export the CLI's temporary
credentials into the shell first:

```bash
eval "$(aws configure export-credentials --format env)"
```

These expire; run the line again in each new shell, or when the error comes back.
Access keys from `aws configure` work without this step.

```bash
terraform apply
```

If you did not set `route53_zone_id`, create an A record for `domain_name` pointing at
the `public_ip` output. Caddy retries the certificate until DNS resolves.

First boot takes a few minutes (packages, then the certificate). Then check, with the
admin token from step 1:

```bash
curl -s -H "Authorization: Bearer <admin-token>" https://<domain_name>/api/status
```

Expect `{"status":"waiting"}`. The full check list is in [testing.md](testing.md)
section 2.

Set `SERVER_URL` in the device's `secrets.h` to the `server_url` output (the origin, without
`/api`; the firmware adds the path). The `api_base_url` output is the base for scripts and
a scheduler.

## Web app

Terraform creates only the infrastructure for the web app: a private S3 bucket, the
GitHub OIDC provider, a deploy role that only this repository's `main` branch can assume,
and read access to the bucket for the instance. The files are deployed by the GitHub
Actions workflow `.github/workflows/deploy-web.yml`, on every push to `main` that
changes `web/`. It stores no AWS keys. Why:
[decisions/0010-deploy-web-app-with-github-actions.md](decisions/0010-deploy-web-app-with-github-actions.md).

| Step | What happens |
|------|--------------|
| 1 | `node --test` in `web/` (also on pull requests) |
| 2 | Sign in to AWS as the deploy role, through GitHub OIDC |
| 3 | `aws s3 sync web/ s3://<web_bucket>/web/ --delete` (tests and tools left out) |
| 4 | SSM Run Command on the instance tagged `Name = reminder-light`: `/usr/local/bin/reminder-light-sync-web` downloads the files and swaps them in |
| 5 | Fetch the site and check it serves the new `sw.js` |

The instance also runs the sync script at first boot, so a replaced instance serves the
last deployed app.

### Set it up once

1. If your AWS account already has an OIDC provider for
   `token.actions.githubusercontent.com` (from another project), set
   `create_github_oidc_provider = false` in `terraform.tfvars`.
2. `terraform apply`. The boot script changed, so this replaces the instance once (a few
   minutes offline; data and IP carry over).
3. Set the repository variables (Settings, Secrets and variables, Actions, Variables).
   They are not secrets: the role can only be assumed from this repository's `main`.
   With the GitHub CLI, run these from `infra/aws`:

| Variable | Value |
|----------|-------|
| `AWS_DEPLOY_ROLE_ARN` | `terraform output -raw deploy_role_arn` |
| `WEB_BUCKET` | `terraform output -raw web_bucket` |
| `AWS_REGION` | `terraform output -raw region` |
| `SITE_URL` | `terraform output -raw server_url` |

```bash
gh variable set AWS_DEPLOY_ROLE_ARN --body "$(terraform output -raw deploy_role_arn)"
```

```bash
gh variable set WEB_BUCKET --body "$(terraform output -raw web_bucket)"
```

```bash
gh variable set AWS_REGION --body "$(terraform output -raw region)"
```

```bash
gh variable set SITE_URL --body "$(terraform output -raw server_url)"
```

4. Run the workflow once by hand: Actions, Web app, Run workflow (on `main`).

Until `AWS_DEPLOY_ROLE_ARN` is set, the workflow only runs the tests.

To roll back, revert the change on `main`; the workflow deploys the reverted files. The
bucket also keeps replaced files for 30 days (versioning).

## Operating it

Shell on the instance (no SSH):

```bash
aws ssm start-session --region us-east-1 --target <instance_id>
```

| Task | How |
|------|-----|
| Server logs | `journalctl -u reminder-light -f` |
| Caddy logs | `journalctl -u caddy -f` |
| Pull the web app again by hand | `sudo /usr/local/bin/reminder-light-sync-web` |
| First-boot log | `/var/log/cloud-init-output.log` |
| Deploy a server code change | `terraform apply`. The server file is embedded in the instance's user data, so a change replaces the instance (a few minutes offline; the device keeps its last light). Data and IP carry over |
| Rotate a secret | `aws ssm put-parameter ... --overwrite`, then `sudo systemctl restart reminder-light` on the instance, and update your scripts. A new enrollment token needs new firmware; paired lights keep working. A light or app token is revoked by deleting the device (`DELETE /api/devices/{id}`) |
| Apply a kernel update | Updates install daily through `dnf5-automatic`, but the instance does not reboot itself: `sudo systemctl reboot` |
| Move to a newer Fedora image or release | For a new release, raise `fedora_version` in `terraform.tfvars` first. Then `terraform apply -replace=aws_instance.server`. Do this before the running release reaches end of life (about 13 months after its release) |
| Restore data | Create a volume from a snapshot in the same availability zone, with tag `Backup = reminder-light`. Then `terraform state rm aws_ebs_volume.data`, `terraform import aws_ebs_volume.data <new-volume-id>`, `terraform apply -replace=aws_instance.server`. Delete the old volume yourself |

## Tear down

The data volume has `prevent_destroy`, so `terraform destroy` stops with an error rather
than delete the database. To really remove everything, delete that `lifecycle` block in
`infra/aws/main.tf` first. Snapshots made by the policy are not deleted by Terraform;
remove them in the EC2 console. Delete the three SSM parameters with
`aws ssm delete-parameter`.

## Limits

- One instance in one availability zone. If it is down, reminders whose windows open
  and close meanwhile are skipped ([server.md](server.md), "Limits"), and a light
  decides how to show that it cannot reach the server.
- The firmware still uses `setInsecure()`. The Caddyfile forces Let's Encrypt as the only
  CA so the firmware can pin its root later; see
  [decisions/0003-insecure-tls-for-prototype.md](decisions/0003-insecure-tls-for-prototype.md).
- The SSM agent is installed from AWS's RPM at first boot (Fedora's image does not
  include it). AWS does not list Fedora as a supported OS for the agent.
- SELinux stays enforcing. The boot script labels the data volume and turns on `httpd_can_network_connect` for Caddy; this has not been checked on a real instance.
