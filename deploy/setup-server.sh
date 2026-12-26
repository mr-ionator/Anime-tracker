#!/usr/bin/env bash
# Sets up Ani Tracker on a fresh Ubuntu server (made for Oracle Cloud Always Free). Run it on the server:
#
#   curl -fsSL https://raw.githubusercontent.com/mr-ionator/Anime-tracker/main/deploy/setup-server.sh -o setup.sh
#   bash setup.sh
#
# First run: installs Docker, downloads the app, asks for your site address and Cloudflare tunnel token,
# and makes a fresh encryption key. Add your AniList/MAL keys to ~/ani-tracker/.env, then run it again to start.
# Later runs update the app to the newest version and restart it.
set -euo pipefail

REPO="https://github.com/mr-ionator/Anime-tracker.git"
DIR="$HOME/ani-tracker"

echo "==> Installing Docker and git"
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq docker.io docker-compose-v2 git
  sudo systemctl enable --now docker
fi

# Small machines (1 GB) run out of memory while building the website: add 2 GB of swap.
mem_mb=$(free -m | awk '/^Mem:/{print $2}')
if [ "$mem_mb" -lt 3000 ] && [ -z "$(swapon --show)" ]; then
  echo "==> Adding swap (this machine has ${mem_mb} MB of memory)"
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab >/dev/null
fi

echo "==> Getting the newest Ani Tracker"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  git clone "$REPO" "$DIR"
fi
cd "$DIR"

set_env() { sed -i "s|^$1=.*|$1=$2|" .env; }
if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo
  read -rp "Your site address, e.g. https://ani.example.com: " url
  url="${url%/}"
  read -rsp "Cloudflare tunnel token (typing is hidden): " token
  echo
  key=$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')
  set_env ENVIRONMENT production
  set_env PUBLIC_URL "$url"
  set_env API_URL "$url"
  set_env FRONTEND_URL "$url"
  set_env CLOUDFLARE_TUNNEL_TOKEN "$token"
  set_env ENCRYPTION_KEY "$key"
  echo
  echo "Saved to $DIR/.env. A new encryption key was made for this server; it's kept in that file."
  echo
  echo "Next: add your live AniList and MyAnimeList keys (and any others) to that file:"
  echo "    nano $DIR/.env"
  echo "then run this script again to start the app."
  exit 0
fi

echo "==> Building and starting (the first build takes a few minutes)"
sudo docker compose --profile tunnel up -d --build
sudo docker image prune -f >/dev/null

url=$(grep '^PUBLIC_URL=' .env | cut -d= -f2-)
echo
echo "==> Waiting for the app to answer"
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null http://127.0.0.1:8000/api/auth/options; then
    echo "Ani Tracker is running. Open $url"
    exit 0
  fi
  sleep 3
done
echo "The app didn't start. See what went wrong with:"
echo "    cd $DIR && sudo docker compose logs --tail 80 api"
exit 1
