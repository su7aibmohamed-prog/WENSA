#!/usr/bin/env bash
# PostgreSQL backup with rotation. Usage: DATABASE_URL=postgresql://... BACKUP_DIR=/backups KEEP_DAYS=14 scripts/backup.sh
set -euo pipefail
: "${DATABASE_URL:?DATABASE_URL is required}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
URL="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql://}"
mkdir -p "$BACKUP_DIR"
FILE="$BACKUP_DIR/wensa_$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
pg_dump --no-owner --no-privileges "$URL" | gzip -9 > "$FILE.tmp"
mv "$FILE.tmp" "$FILE"
chmod 600 "$FILE"
find "$BACKUP_DIR" -name 'wensa_*.sql.gz' -mtime +"$KEEP_DAYS" -delete
echo "backup written: $FILE"
