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
S3 and data transfer under $1, a domain about $12/year, Elastic IP free while attached. **About $30/month**,
which the new-account credits should cover for months. AI calls are billed separately by Anthropic.

Take the steps in order. Anything in `ALL_CAPS` is a value you choose or copy. Region throughout:
**us-west-2 (Oregon)**, the cheapest US West region.

---

## 1. Account safety and spending alerts (do these first)

1. Create the AWS account (it asks for a card even with credits). Then, for the **root user**: turn on
   **MFA** (an authenticator app). Use root only for billing from now on.
2. **IAM Identity Center** (or IAM): create an admin user for yourself with MFA, and sign in as that user for
   everything below.
3. **Billing > Budgets**: create a monthly cost budget of **$40** with email alerts at 25%, 50%, 80% and
   100%, actual and forecast. Check **Billing > Credits** to see your credits and when they expire.
4. In the **Anthropic console**, set a monthly spending limit for the API key the site will use.

## 2. S3: where resumes and PDFs are kept

1. **S3 > Create bucket**: name `BUCKET` (e.g. `jobagents-files-<random>`), region us-west-2.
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
- Engine **PostgreSQL 17**, template **Free tier** (or Dev/Test), **Single-AZ**.
- Identifier `jobagents-db`, master username `jobagents`, a long random **DB_PASSWORD** (store it in a
  password manager).
- Instance **db.t4g.micro**, storage **20 GB gp3**, storage autoscaling off.
- Connectivity: default VPC, **Public access: No**, security group **`jobagents-db`** only.
- Additional configuration: initial database name **`jobagents`**, automated backups **7 days**,
  encryption on, **deletion protection on**.

When it's ready, copy its **endpoint** (`DB_ENDPOINT`, like `jobagents-db.xxxx.us-west-2.rds.amazonaws.com`).

## 6. EC2: the server

**EC2 > Launch instance**:
- Name `jobagents`, image **Ubuntu Server 24.04 LTS (64-bit Arm)**, type **t4g.small** (2 GB memory: the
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
AWS_REGION=us-west-2
RENDERER=docker
RENDER_TMP_DIR=/srv/jobagents/render-tmp
DOCKER_GID=DOCKER_GID
SCORER_MODE=live
ANTHROPIC_API_KEY=YOUR_ANTHROPIC_KEY
MONTHLY_BUDGET_FREE_USD=3.00
SITE_DAILY_BUDGET_USD=10.00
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
