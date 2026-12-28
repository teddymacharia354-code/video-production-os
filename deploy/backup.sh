#!/bin/sh
set -eu
umask 077
export PGPASSWORD="$POSTGRES_PASSWORD"
until pg_isready -h 127.0.0.1 -p 55432 -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null; do
  sleep 5
done
while true; do
  output="/backups/video-os-$(date -u +%Y%m%dT%H%M%SZ).dump"
  pg_dump -h 127.0.0.1 -p 55432 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$output.partial"
  pg_restore -l "$output.partial" >/dev/null
  mv "$output.partial" "$output"
  echo "Created a PostgreSQL backup and validated its index."
  sleep 86400
done
