# Running Saheb Telecom on Your Raspberry Pi 4

This guide has two parts:
- **[Test on your computer first](#test-on-your-computer-first)** — run everything locally before touching the Pi
- **[Deploy on the Pi](#deploy-on-the-pi)** — go live

---

## Test on your computer first

This runs the full app on your laptop or PC so you can check everything works before deploying to the Pi.

### What you need

- **Docker Desktop** installed: https://www.docker.com/products/docker-desktop/ (Windows or Mac)  
  On Linux: `curl -fsSL https://get.docker.com | sh`

### Steps

**1. Get the code**
```bash
git clone https://github.com/hargovind-git/sahebtelecom.git
cd sahebtelecom
```

**2. Create your local settings file**
```bash
cp .env.local.example .env
```
No changes needed — the defaults work for local testing.

**3. Build and start**
```bash
docker compose -f compose.yaml -f compose.local.yml up -d --build
```
First time takes 5–10 minutes (downloading Python, installing packages). After that it's fast.

**4. Create your login**
```bash
docker compose exec app python manage.py create_owner aneesh
```

**5. Open the app**  
Go to **http://localhost:8080/erp/** in your browser.

That's it. When you're done testing, stop everything with:
```bash
docker compose -f compose.yaml -f compose.local.yml down
```

---

## Deploy on the Pi

This guide walks you through getting the shop live on your Pi. It should take about 30 minutes the first time.

---

## What you need before starting

1. **Raspberry Pi 4** (4 GB recommended) with Raspberry Pi OS Lite (64-bit) installed and SSH access.
2. **Docker + Docker Compose** – install with:
   ```
   curl -fsSL https://get.docker.com | sh
   sudo usermod -aG docker $USER
   ```
   Log out and back in after that, then check it works: `docker ps`

3. **Cloudflare Tunnel token** – you need a tunnel pointed at your Pi. In Cloudflare Zero Trust → Networks → Tunnels, create a tunnel and copy the token. You'll put this in `.env` below.

4. **GitHub Container Registry access** – the Docker image is built automatically by GitHub Actions every time code is pushed to main. To pull it on the Pi:
   ```
   docker login ghcr.io -u hargovind-git
   ```
   It will ask for a password — use a GitHub Personal Access Token with `read:packages` scope (GitHub → Settings → Developer Settings → Personal access tokens → Tokens (classic)).

---

## First-time setup on the Pi

### 1. Get the code

```bash
git clone https://github.com/hargovind-git/sahebtelecom.git
cd sahebtelecom
```

### 2. Create your settings file

```bash
cp .env.example .env
nano .env
```

Fill in every line that says `change-me`:

| Setting | What to put |
|---|---|
| `SECRET_KEY` | A long random string – go to [https://djecrety.ir](https://djecrety.ir) and copy what it generates |
| `POSTGRES_PASSWORD` | Any strong password for the database (you won't type this daily, just make it long) |
| `DATABASE_URL` | Same password as above: `postgres://saheb:YOUR-PASSWORD@db:5432/saheb` |
| `TUNNEL_TOKEN` | The token from Cloudflare (see above) |
| `BACKUP_PASSPHRASE` | A passphrase to lock your backups – write this down somewhere safe offline |

Leave `APP_IMAGE`, `BACKUP_INTERVAL_HOURS`, `BACKUP_KEEP`, and `RCLONE_REMOTE` as they are for now.

### 3. Start everything

```bash
docker compose pull
docker compose up -d
```

This downloads the app image and starts the database, the app, Caddy (web server), Cloudflare Tunnel, and the automatic backup. It takes a couple of minutes the first time.

Check it's all running:
```bash
docker compose ps
```
All services should show `Up` or `healthy`.

### 4. Create your login

```bash
docker compose exec app python manage.py create_owner aneesh
```

It will ask for a password twice. Use something you'll remember, 10+ characters.

After logging in at your tunnel URL (e.g. `https://erp.sahebtelecom.in/erp/`), go to your profile to set up two-factor authentication.

### 5. Add your payment methods and business settings

Log in and go to **Data → Payment methods** to add Cash, UPI, etc.  
Go to **Data → Business settings** to add your shop name, GST number, and WhatsApp number.

---

## Keeping it up to date

Every time code is pushed to GitHub, GitHub Actions automatically builds a new image. To update your Pi:

```bash
cd sahebtelecom
git pull
docker compose pull
docker compose up -d
```

The app restarts with the new version. Usually takes under a minute.

---

## Backups

Backups run automatically every 6 hours. Each backup is encrypted with your `BACKUP_PASSPHRASE` and saved in `sahebtelecom/backups/` on the Pi. The last 28 are kept.

**To run a backup right now:**
```bash
docker compose run --rm backup /deploy/backup.sh
```

**To test that your last backup is good:**
```bash
docker compose run --rm backup /deploy/backup.sh --verify-latest
```

**To also copy backups off the Pi** (e.g. to Google Drive): set up rclone (`rclone config`) and put the remote path in `RCLONE_REMOTE` in your `.env`, e.g. `gdrive:saheb-backups`. Then restart the backup service: `docker compose restart backup`.

---

## Checking logs

```bash
# See what the app is doing right now
docker compose logs app --tail=50

# Watch logs live
docker compose logs -f app

# All services at once
docker compose logs --tail=20
```

---

## Troubleshooting

**"Site is not reachable" after setup**  
Check the tunnel: `docker compose logs cloudflared`. If you see an authentication error, your `TUNNEL_TOKEN` in `.env` may be wrong.

**App shows an error page**  
Check `docker compose logs app` for details.

**Database won't start**  
Check `docker compose logs db`. If the data folder got corrupted (can happen with sudden power loss on SD cards), you may need to restore from a backup.

**Forgot your password**  
```bash
docker compose exec app python manage.py changepassword aneesh
```

**Check how much disk space is left**  
```bash
df -h /
du -sh backups/
```

---

## What runs where

| Service | What it does |
|---|---|
| `db` | PostgreSQL database – stores all your sales, inventory, etc. |
| `app` | The shop management app (Django) |
| `caddy` | Web server that sits in front of the app |
| `cloudflared` | Cloudflare Tunnel – gives you a public URL without port-forwarding |
| `backup` | Runs every 6 hours and saves an encrypted backup |
