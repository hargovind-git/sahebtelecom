#!/bin/sh
# Encrypted database + uploads backup, copied off the Pi when RCLONE_REMOTE is set.
#   One run:      docker compose run --rm backup /deploy/backup.sh
#   Restore test: docker compose run --rm backup /deploy/backup.sh --verify-latest
set -eu

apk add --no-cache gnupg rclone >/dev/null 2>&1 || true

KEEP="${BACKUP_KEEP:-28}"
INTERVAL_HOURS="${BACKUP_INTERVAL_HOURS:-6}"
: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE must be set}"

encrypt() { gpg --batch --yes --pinentry-mode loopback --passphrase "$BACKUP_PASSPHRASE" --symmetric --cipher-algo AES256 -o "$2" "$1"; }
decrypt() { gpg --batch --yes --pinentry-mode loopback --passphrase "$BACKUP_PASSPHRASE" -d -o "$2" "$1"; }

run_backup() {
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  tmp="/tmp/saheb-$stamp"
  mkdir -p "$tmp" /backups
  pg_dump --format=custom --no-owner -f "$tmp/db.dump"
  tar -C /media -czf "$tmp/media.tar.gz" .
  tar -C "$tmp" -cf "$tmp/bundle.tar" db.dump media.tar.gz
  encrypt "$tmp/bundle.tar" "/backups/saheb-$stamp.tar.gpg"
  rm -rf "$tmp"
  echo "backup ok: saheb-$stamp.tar.gpg ($(du -h "/backups/saheb-$stamp.tar.gpg" | cut -f1))"
  # Keep only the newest $KEEP local copies.
  ls -1t /backups/saheb-*.tar.gpg | tail -n +"$((KEEP + 1))" | xargs -r rm -f
  if [ -n "${RCLONE_REMOTE:-}" ]; then
    rclone --config /deploy/rclone.conf copy "/backups/saheb-$stamp.tar.gpg" "$RCLONE_REMOTE" && echo "copied off-site to $RCLONE_REMOTE"
  else
    echo "WARNING: RCLONE_REMOTE not set; backup exists only on this Pi"
  fi
}

verify_latest() {
  latest="$(ls -1t /backups/saheb-*.tar.gpg | head -n1)"
  tmp="/tmp/verify"; rm -rf "$tmp"; mkdir -p "$tmp"
  decrypt "$latest" "$tmp/bundle.tar"
  tar -C "$tmp" -xf "$tmp/bundle.tar"
  psql -q -c "DROP DATABASE IF EXISTS saheb_restore_test" -c "CREATE DATABASE saheb_restore_test"
  pg_restore --no-owner -d saheb_restore_test "$tmp/db.dump"
  live="$(psql -tA -c 'SELECT count(*) FROM ledger_journalline')"
  restored="$(psql -tA -d saheb_restore_test -c 'SELECT count(*) FROM ledger_journalline')"
  psql -q -c "DROP DATABASE saheb_restore_test"
  rm -rf "$tmp"
  echo "restore test of $(basename "$latest"): live journal lines=$live, restored=$restored"
}

case "${1:-}" in
  --loop)
    while true; do run_backup || echo "BACKUP FAILED"; sleep "$((INTERVAL_HOURS * 3600))"; done ;;
  --verify-latest)
    verify_latest ;;
  *)
    run_backup ;;
esac
