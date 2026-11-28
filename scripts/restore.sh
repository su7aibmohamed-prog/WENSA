#!/usr/bin/env bash
# Restore a backup produced by backup.sh. Usage: DATABASE_URL=postgresql://... scripts/restore.sh backups/wensa_XXXX.sql.gz
set -euo pipefail
: "${DATABASE_URL:?DATABASE_URL is required}"
FILE="${1:?backup file required}"
URL="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql://}"
gunzip -c "$FILE" | psql --set ON_ERROR_STOP=1 "$URL"
echo "restored: $FILE"
