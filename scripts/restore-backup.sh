#!/bin/sh
# Manually restore seed/backup.dump into Postgres.
#
# - If the Compose `postgres` service is running, restores into it.
# - Otherwise restores into DATABASE_URL from the repo-root .env.
# The target database should be empty/fresh (schemas are dropped and
# recreated via --clean --if-exists where objects already exist).
#
# Safety: restoring into a Neon/cloud DATABASE_URL is refused unless
# FORCE_RESTORE=1 — the production Neon database is already seeded.
set -eu

cd "$(dirname "$0")/.."
DUMP=seed/backup.dump

if [ ! -f "$DUMP" ]; then
  echo "Missing $DUMP" >&2
  exit 1
fi

if command -v docker >/dev/null 2>&1 && docker compose ps postgres --status running -q 2>/dev/null | grep -q .; then
  echo "Restoring $DUMP into the Compose postgres service ..."
  docker compose exec -T postgres pg_restore --clean --if-exists --no-owner --no-privileges -U tombstone -d tombstone < "$DUMP"
  echo "Done. Postgres already contains the extraction data."
  exit 0
fi

URL=$(grep -E '^DATABASE_URL=' .env 2>/dev/null | tail -n 1 | cut -d '=' -f 2- || true)

case "$URL" in
  *neon.tech*)
    if [ "${FORCE_RESTORE:-}" != "1" ]; then
      echo "Refusing to restore into Neon (already seeded). Set FORCE_RESTORE=1 to override." >&2
      exit 1
    fi
    ;;
esac

if [ -z "$URL" ]; then
  echo "DATABASE_URL is not set in .env and no Compose postgres service is running." >&2
  exit 1
fi

echo "Restoring $DUMP into DATABASE_URL ..."
pg_restore --clean --if-exists --no-owner --no-privileges --dbname="$URL" "$DUMP"
echo "Done. Postgres already contains the extraction data."
