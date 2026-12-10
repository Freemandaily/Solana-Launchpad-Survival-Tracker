#!/bin/sh
# Postgres entrypoint init hook (mounted into /docker-entrypoint-initdb.d/).
# Runs ONCE, only when the data volume is first created: restores the seed
# dump (seed/backup.dump) so reviewers get a populated database instantly.
# Later restarts skip init scripts entirely, so restored data is preserved.
set -e

if [ -f /seed/backup.dump ]; then
  echo "Restoring seed data from /seed/backup.dump ..."
  pg_restore --no-owner --no-privileges -U "$POSTGRES_USER" --dbname="$POSTGRES_DB" /seed/backup.dump
  echo "Seed restore complete: Postgres already contains the extraction data."
else
  echo "No /seed/backup.dump found; starting with an empty database."
fi
