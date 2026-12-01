# Saheb Telecom

Website, online shop and shop-management ERP for Saheb Telecom (mobile repairs and accessories).
Self-hosted on a Raspberry Pi 4 behind Cloudflare Tunnel at **sahebtelecom.in**.

Plan: see the "Saheb Telecom: Platform Plan" doc in the project.

## What is built (Phase 1: database and authentication)

- **Login security:** Argon2 password hashing, two-factor login (authenticator app) required for every ERP page,
  lockout after 5 wrong passwords (1 hour), Content Security Policy and secure cookies.
- **Roles:** `Owner` (everything) and `Staff` (limited; grows as modules are added).
- **Audit log:** logins, failed logins, user and settings changes, every posting. PostgreSQL blocks any edit or delete of it.
- **Double-entry ledger:** chart of accounts (38 accounts), `post_entry()` / `reverse_entry()`, financial-year
  numbering (`JV/26-27/00001`), period lock. PostgreSQL triggers guarantee that every entry balances, has 2+ lines,
  is never edited or deleted, and is never posted into a locked period.
- **Reports core:** trial balance, profit & loss, balance sheet, cash and bank, used by the dashboard.
- **Tests:** 25 tests, including the plan's worked example (net profit ₹52,000, cash+bank ₹2,37,000,
  ROI 26%, capital recovered 7.5%).

## Run locally

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env   # set SECRET_KEY, DEBUG=True, DATABASE_URL to a local PostgreSQL 16, SECURE_COOKIES=False
python manage.py migrate
python manage.py create_owner aneesh
python manage.py runserver   # http://127.0.0.1:8000/erp/
pytest
```

## Raspberry Pi setup (Phase 0)

1. **Storage.** The Pi currently boots from an SD card. Move to a USB 3 SSD before entering real data
   (Raspberry Pi Imager → write Raspberry Pi OS Lite 64-bit to the SSD; set USB boot). Until then: use a
   high-endurance SD card, keep `BACKUP_INTERVAL_HOURS=6`, and do not enable swap on the card.
2. **OS.** `sudo apt update && sudo apt full-upgrade`, then `sudo apt install unattended-upgrades ufw`,
   `sudo ufw default deny incoming && sudo ufw allow from 192.168.0.0/16 to any port 22 && sudo ufw enable`.
   SSH with keys only (`PasswordAuthentication no`).
3. **Docker.** `curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker $USER`.
4. **Cloudflare.** Add `sahebtelecom.in` to a free Cloudflare account and change the nameservers at your registrar.
   In Zero Trust → Networks → Tunnels create a tunnel, copy its token into `.env` as `TUNNEL_TOKEN`, and add public
   hostnames `sahebtelecom.in`, `www.sahebtelecom.in` and `erp.sahebtelecom.in` → `http://caddy:80`.
   In Zero Trust → Access → Applications protect `erp.sahebtelecom.in` with an email one-time-pin policy for your email.
   SSL/TLS → Edge certificates → turn on "Always Use HTTPS".
5. **App.** Clone this repo on the Pi, `cp .env.example .env`, fill it in (`openssl rand -base64 48` for secrets), then
   `docker compose up -d` and `docker compose exec app python manage.py create_owner aneesh`.
6. **Backups off the Pi.** `docker run --rm -it -v $PWD/deploy:/config/rclone rclone/rclone config` to link Google Drive
   (saved to `deploy/rclone.conf`, which is git-ignored), set `RCLONE_REMOTE=gdrive:saheb-backups`, `docker compose up -d backup`.
   Test a restore monthly: `docker compose run --rm backup /deploy/backup.sh --verify-latest`.
   **Keep `BACKUP_PASSPHRASE` written down offline**: without it backups cannot be opened.

Memory on a 4 GB Pi 4: PostgreSQL ≤ 768 MB, app ≤ 768 MB (2 Gunicorn workers), Caddy, cloudflared and backup ≤ 512 MB.

## Rules for every future module

- Money is `Decimal` with 2 places, never float.
- Modules post money only through `apps.ledger.services.post_entry()`; posted entries are corrected by `reverse_entry()`.
- Master data is soft-deleted (`SoftDeleteModel`), financial records never.
- Every change is audited; new models call `apps.core.audit.register(Model)`.
