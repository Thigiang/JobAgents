# Putting JobAgents on AWS (beta for friends)

One server (EC2) runs the website, the API, the worker, the daily fetch and the PDF sandbox, with Docker.
The database is RDS (managed PostgreSQL, backed up daily) and files are in S3 (private, encrypted).

```
friends' browsers ──HTTPS──▶ EC2: Caddy ─▶ API ─┐
                                       worker ──┼──▶ RDS PostgreSQL (private, no internet access)
                                       fetcher ─┘    S3 bucket (private)
                                       worker ──▶ PDF sandbox containers (no network)
```

Rough cost: EC2 t4g.small about $12/month + 30 GB disk about $3, RDS db.t4g.micro about $13 + storage $2,
S3 and data transfer under $1, the public IP address (Elastic IP) about $3.65, a domain about $12/year. **About $33/month**,
which the new-account credits should cover for months. AI calls are billed separately by Anthropic.

Take the steps in order. Anything in `ALL_CAPS` is a value you choose or copy. Region throughout:
**us-east-2 (Ohio)**. Accounts made with AWS's new project-based sign-up (Sept 2026 onward) get a fixed
region from the contact address, and for the US that is Ohio. From the Bay Area it adds only about 60 ms
per page load. On a classic account you can pick any region; then use that one everywhere below instead.

---

## 1. Account safety and spending alerts (do these first)

This guide's account uses AWS's **new project-based sign-up** (the console shows a project name and the
menu items Projects, Team, Billing, Profile; settings are at settings.aws.com). Facts that matter here:
there is **no root user** (your Builder ID or Google/GitHub/Apple sign-in owns the account, and you are
already the project's admin), extra IAM users can't sign in to the console, and the region is fixed.

1. **MFA** on the identity you sign in with: for an AWS Builder ID, settings.aws.com > Manage security and
   sign-in > Security > Register device > Authenticator app; for Google, GitHub or Apple, turn on 2-step
   verification there. If you can, register a second device: losing every MFA device locks you out.
2. **Credits and plan**: AWS Settings > Billing shows the credits left and the days left on the Free plan.
   On the Free plan nothing is charged; when credits or the 6 months run out you must **Upgrade** to the
   Paid plan (whole account, can't be undone) or the project stops. Do it a few weeks before.
3. **Spend limit** (Paid plan only): right after upgrading, AWS Settings > Billing > Cost by project >
   Spend limit > Set limit, **$40**. AWS emails at 50%, 75% and 90%. At the limit it pauses the project
   (data kept; deleted if left paused 90 days), so raise the limit rather than let it hit.
4. In the **Anthropic console**, set a monthly spending limit for the API key the site will use.

Classic account instead (root user with an email)? Turn on MFA for root, create an admin user in IAM
Identity Center and use it for everything, and make a $40 monthly budget in Billing > Budgets.

## 2. S3: where resumes and PDFs are kept

1. **S3 > Create bucket**: name `BUCKET` (e.g. `jobagents-files-<random>`), region us-east-2.
   - **Block all public access**: on (the default; leave it on).
   - **Default encryption**: SSE-S3.
   - **Versioning**: off (when someone deletes their account, their files must really go).

## 3. The server's permission to use the bucket (no keys needed)

1. **IAM > Policies > Create policy**, JSON, then name it `jobagents-s3`:
   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
        "Resource": "arn:aws:s3:::BUCKET/*"},
       {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET"}
     ]
   }
   ```
2. **IAM > Roles > Create role**: trusted entity **AWS service: EC2**, attach `jobagents-s3`, name it
   `jobagents-server`. The server will get short-lived credentials from this role automatically; no AWS keys
   go in `.env`, so none can leak.

## 4. Network rules (security groups)

**EC2 > Security groups**, in the default VPC:
- `jobagents-web`: inbound **HTTP 80** and **HTTPS 443** from anywhere; **SSH 22 from My IP only**.
- `jobagents-db`: inbound **PostgreSQL 5432** from the security group `jobagents-web` only (pick it as the
  source). Nothing else can reach the database.

## 5. RDS: the database

**RDS > Create database**, Standard create:
- Engine **PostgreSQL** (17 or 18), template **Free tier** (or Dev/Test), **Single-AZ**.
- Identifier `jobagents-db`, master username `jobagents`, a long random **DB_PASSWORD** (store it in a
  password manager).
- Instance **db.t4g.micro**, storage **20 GB gp3**, storage autoscaling off.
- Connectivity: default VPC, **Public access: No**, security group **`jobagents-db`** only.
- Additional configuration: initial database name **`jobagents`**, automated backups **7 days** (the Free plan allows only 1; step 11 adds a nightly copy),
  encryption on, **deletion protection on**.

When it's ready, copy its **endpoint** (`DB_ENDPOINT`, like `jobagents-db.xxxx.us-east-2.rds.amazonaws.com`).

## 6. EC2: the server

**EC2 > Launch instance**:
- Name `jobagents`, image **Ubuntu Server 26.04 LTS (or 24.04 LTS), 64-bit Arm**, type **t4g.small** (2 GB memory: the
  PDF sandbox needs it).
- Key pair: create one (`.pem` file); keep it private. It's how you log in with SSH.
- Network: security group **`jobagents-web`**. Storage **30 GB gp3**.
- Advanced details: IAM instance profile **`jobagents-server`**; metadata **IMDSv2 required**.

Then **Elastic IPs > Allocate** and **associate** it with the instance, so its address never changes
(`SERVER_IP`).

## 7. Domain name

Register a domain (Route 53 or any registrar, about $12/year) and add an **A record** pointing `DOMAIN`
(e.g. `jobagents.example.com`) to `SERVER_IP`. Caddy needs this to get the HTTPS certificate.

## 8. Set up the server

Log in: `ssh -i KEY.pem ubuntu@SERVER_IP`, then:

```bash
sudo apt-get update && sudo apt-get -y upgrade
sudo apt-get install -y docker.io docker-compose-v2 docker-buildx git unattended-upgrades
sudo usermod -aG docker ubuntu && newgrp docker            # use Docker without sudo
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab  # extra memory for building images
sudo mkdir -p /srv/jobagents/render-tmp && sudo chmod 1777 /srv/jobagents/render-tmp
```

Get the code (the repository is private): on the server run `ssh-keygen -t ed25519`, add the contents of
`~/.ssh/id_ed25519.pub` to the GitHub repository as a **read-only deploy key**, then:

```bash
git clone -b website git@github.com:Thigiang/JobAgents.git ~/jobagents && cd ~/jobagents
```

## 9. Settings: `~/jobagents/.env` on the server

Create it with `nano .env`, then `chmod 600 .env`. It holds secrets: never commit or share it.

```
ENVIRONMENT=production
DATABASE_URL=postgresql+psycopg://jobagents:DB_PASSWORD@DB_ENDPOINT:5432/jobagents?sslmode=require
DOMAIN=DOMAIN
ACME_EMAIL=YOUR_EMAIL
PUBLIC_URL=https://DOMAIN
ALLOWED_ORIGINS=["https://DOMAIN"]
COOKIE_SECURE=true
STORAGE_BACKEND=s3
S3_BUCKET=BUCKET
AWS_REGION=us-east-2
RENDERER=docker
RENDER_TMP_DIR=/srv/jobagents/render-tmp
DOCKER_GID=DOCKER_GID
SCORER_MODE=live
ANTHROPIC_API_KEY=YOUR_ANTHROPIC_KEY
MONTHLY_BUDGET_FREE_USD=20.00
SITE_DAILY_BUDGET_USD=20.00
PAYMENTS_ON=false
```

`DOCKER_GID` is the number printed by `getent group docker | cut -d: -f3`. If any setting is unsafe for
production, the app refuses to start and lists what to fix.

## 10. Start it

```bash
docker build -t jobagents-render:1 backend/render                      # the PDF sandbox (10-20 minutes)
docker compose -f docker-compose.prod.yml build                        # the app images
docker compose -f docker-compose.prod.yml run --rm migrate             # create the tables in RDS
docker compose -f docker-compose.prod.yml run --rm api python -m app.cli seed-boards
docker compose -f docker-compose.prod.yml up -d                        # web, api, worker, fetcher
docker compose -f docker-compose.prod.yml ps
```

Open `https://DOMAIN`: sign up, upload a resume, set your search settings. The fetcher starts the first
job fetch right away (about 15 minutes), then repeats every 24 hours.

## 11. Nightly backup

RDS keeps only 1 day of its own backups on the Free plan. `deploy/backup-db.sh` adds a nightly copy of the
database to the bucket's `backups/` folder. It sends nothing anywhere else.

1. **S3 > your bucket > Management > Create lifecycle rule**: name `delete-old-backups`, scope **Limit to a
   prefix**: `backups/`, action **Expire current versions of objects** after **7** days. That matches the
   privacy page: deleted accounts are gone from backups within a week.
2. On the server, run it once by hand. It should end with `saved s3://.../backups/db-DATE.dump`:
   ```bash
   ~/jobagents/deploy/backup-db.sh
   ```
3. Schedule it every night at 11:00 UTC (3 am Pacific in winter, 4 am in summer):
   ```bash
   (crontab -l 2>/dev/null; echo "0 11 * * * $HOME/jobagents/deploy/backup-db.sh >> $HOME/backup.log 2>&1") | crontab -
   ```
   `crontab -l` shows the schedule; `tail ~/backup.log` shows the last runs.

To restore a backup (only if something has gone wrong): download it from S3 to the server, then
`docker run --rm -i -e DB_URL postgres:18-alpine sh -c 'pg_restore --clean --if-exists --no-owner --dbname="$DB_URL"' < db-DATE.dump`,
with `DB_URL` set to the `postgresql://...` form of `DATABASE_URL`. Ask for help before doing this: it
replaces the current data.

## Everyday tasks

| Task | Command (in `~/jobagents`) |
|---|---|
| See what's running | `docker compose -f docker-compose.prod.yml ps` |
| Watch the worker or API | `docker compose -f docker-compose.prod.yml logs -f worker` |
| Update to new code | `git pull && docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml run --rm migrate && docker compose -f docker-compose.prod.yml up -d` |
| A friend forgot their password | `docker compose -f docker-compose.prod.yml run --rm api python -m app.cli reset-password FRIEND_EMAIL` (tell them privately; they change it after logging in) |
| Pause all AI spending | set `SCORER_MODE=off` in `.env`, then `docker compose -f docker-compose.prod.yml up -d` |
| See this month's AI spending | AWS isn't involved: check the Anthropic console, or the `api_calls` table |

## What isn't set up yet (fine for a friends beta)

- **Email**: no sign-up confirmation or "forgot password" emails (use the reset command above). Needs an
  email service such as Amazon SES.
- **Monitoring**: no alert if the site goes down. A free uptime checker (pointing at `https://DOMAIN/api/health`)
  is the easy first step.
- **Privacy policy and terms**: write a short page before inviting people beyond close friends. The site
  stores resumes, which are personal data, and sends resume text to Anthropic for AI features.
- **Payments**: off (`PAYMENTS_ON=false`); Stripe can be turned on later (backend/README.md).
