#!/usr/bin/env bash
# Nightly database backup: copies the whole database into the site's OWN S3 bucket, folder backups/.
#
# That is all it does. It sends nothing anywhere else: the copy goes only to S3_BUCKET from .env, the same
# private, encrypted bucket that already holds the resumes. An S3 rule deletes backups after 7 days
# (deploy/README.md, "Nightly backup"), so deleted accounts are fully gone within a week, as the privacy
# page says.
#
# Run it from cron on the server (see deploy/README.md), or by hand: ~/jobagents/deploy/backup-db.sh
set -euo pipefail

cd "$(dirname "$0")/.."               # the jobagents folder, where .env is
setting() { grep -E "^$1=" .env | tail -n 1 | cut -d= -f2-; }

# pg_dump speaks plain postgresql://, not SQLAlchemy's postgresql+psycopg://
DB_URL="$(setting DATABASE_URL | sed 's#^postgresql+psycopg://#postgresql://#')"
BUCKET="$(setting S3_BUCKET)"
if [ -z "$DB_URL" ] || [ -z "$BUCKET" ]; then
  echo "DATABASE_URL or S3_BUCKET missing from .env" >&2
  exit 1
fi
KEY="backups/db-$(date -u +%Y-%m-%d).dump"
export DB_URL KEY

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT             # the local copy is always removed, even if something fails

# 1. Copy the database into one compressed file. pg_dump 18 handles PostgreSQL 18 and anything older.
#    The password reaches the container as an environment
#    variable, so it never appears on a command line.
docker run --rm -e DB_URL postgres:18-alpine \
  sh -c 'pg_dump --dbname="$DB_URL" --format=custom --no-owner --no-privileges' > "$TMP"
if [ ! -s "$TMP" ]; then
  echo "Backup came out empty; nothing uploaded" >&2
  exit 1
fi

# 2. Upload it to the bucket, encrypted, using the server's own AWS role (no keys involved).
#    It runs as this user, so it can read the private temporary file.
docker run --rm --user "$(id -u):$(id -g)" --env-file .env -e KEY -v "$TMP:/backup.dump:ro" jobagents-app python -c '
import os, boto3
boto3.client("s3", region_name=os.environ["AWS_REGION"]).upload_file(
    "/backup.dump", os.environ["S3_BUCKET"], os.environ["KEY"],
    ExtraArgs={"ServerSideEncryption": "AES256"})
'

echo "$(date -u '+%Y-%m-%d %H:%M') UTC: saved s3://$BUCKET/$KEY ($(du -h "$TMP" | cut -f1))"
