# Going live: Cloudflare and Google Play

## How it fits together

```
Android app / browser ──https──> Cloudflare (your domain) ──tunnel──> your server
                                                                       ├─ API + website
                                                                       ├─ worker (syncs Stremio every 5 min)
                                                                       └─ PostgreSQL
```

Users never type a server address: your domain is built into the app.

Cloudflare provides the domain's DNS, HTTPS and protection, and the tunnel is free. It does not run this
server: the Python API, the always-on sync worker and the database need a machine that stays on. A small
VPS (2 GB RAM is plenty to start) is the usual choice. Your own PC works for testing, but the app is down
whenever it sleeps.

## 1. Domain and server

1. **Domain:** in Cloudflare, buy one under **Domain Registration** (or move an existing one's DNS to Cloudflare).
2. **Server:** an [Oracle Cloud Always Free](https://www.oracle.com/cloud/free/) machine. Create an instance
   with **Ubuntu 24.04**, shape **VM.Standard.A1.Flex** (Ampere, ARM) with 1–4 OCPUs and 6–24 GB memory, and
   download the SSH key it offers. If A1 says "out of capacity", try another availability domain, try again
   later, or use **VM.Standard.E2.1.Micro** (1 GB; the setup script adds swap). No ports need opening: the
   tunnel connects out from the server.
3. **Tunnel:** in Cloudflare, **Zero Trust → Networks → Tunnels → Create a tunnel** (type *Cloudflared*).
   Copy the token from the install command it shows (the long text after `--token`). Then add a
   **public hostname**: your domain (or a subdomain such as `ani`), service type `HTTP`, URL `api:8000`.

## 2. Install

SSH into the server and run:

```bash
curl -fsSL https://raw.githubusercontent.com/mr-ionator/Anime-tracker/main/deploy/setup-server.sh -o setup.sh
bash setup.sh
```

The first run installs Docker, downloads the app, asks for your site address and tunnel token, and makes a
new encryption key. Then add the keys below with `nano ~/ani-tracker/.env` and run `bash setup.sh` again to
start. Running it again later updates to the newest version (migrations run on start).

| Setting | Where it comes from |
|---|---|
| `GOOGLE_CLIENT_ID` / `SECRET` | [Google Cloud credentials](https://console.cloud.google.com/apis/credentials): OAuth client, *Web application*, redirect `PUBLIC_URL/api/auth/google/callback`. Publish the consent screen, or only test users can sign in |
| `ANILIST_CLIENT_ID` / `SECRET` | [AniList developer settings](https://anilist.co/settings/developer), redirect `PUBLIC_URL/api/integrations/anilist/callback`. One redirect per client, so keep a separate one for local development |
| `MAL_CLIENT_ID` / `SECRET` | [MAL API config](https://myanimelist.net/apiconfig): add `PUBLIC_URL/api/integrations/mal/callback` as a second line under the local redirect |
| `TRAKT_CLIENT_ID` / `SECRET` (optional) | [Trakt apps](https://trakt.tv/oauth/applications), redirect `PUBLIC_URL/api/integrations/trakt/callback` |
| `SIMKL_CLIENT_ID` / `SECRET` (optional) | [Simkl developer settings](https://simkl.com/settings/developer/), redirect `PUBLIC_URL/api/integrations/simkl/callback`. Free until the app earns US$150 a month; then Simkl requires a commercial licence |
| `SMTP_*`, `EMAIL_FROM` | an email service such as Resend or Brevo (verify your domain with it) |
| `SUPPORT_EMAIL` | a contact address for the privacy page. It is public, so don't use a personal one |

Keep `.env` on the server only, and keep a private copy of `ENCRYPTION_KEY`: without it, saved connections
can't be read. Never commit it or paste it into a chat.

## 3. Look after it

```bash
cd ~/ani-tracker
sudo docker compose logs --tail 80 api      # what the website/API is doing
sudo docker compose logs --tail 80 worker   # syncing
sudo docker compose exec -T db pg_dump -U anime anime > backup-$(date +%F).sql   # back up the database
```

## 4. Build the Android release

Do this on the computer with the Android SDK.

```bash
android/create-upload-key.sh
```

Choose a strong password and back up `~/.android/ani-tracker-upload.jks` with it.

```bash
android/build-release.sh https://ani.example.com
```

This produces `android/app/build/outputs/bundle/release/app-release.aab`. Commit your changes before each
upload: the version number is the number of commits.

The application id `io.github.mrionator.anitracker` cannot be changed after the first upload. If you want
a brand name in it, change `applicationId` (and the sign-in link scheme in `AndroidManifest.xml` and
`APP_SCHEME` in `backend/app/api/routes/signin.py`) before then.

## 5. Publish on Google Play

1. Register a [Play Console](https://play.google.com/console) developer account (one-time US$25, identity check).
2. Create the app and upload the `.aab` to a **closed testing** track. Keep Play App Signing switched on.
3. Personal accounts created after 13 November 2023 must have
   [at least 12 testers opted in for 14 days in a row](https://support.google.com/googleplay/android-developer/answer/14151465)
   before they can apply for production.
4. Fill in the store listing (512×512 icon, 1024×500 feature graphic, phone screenshots), content rating and
   **Data safety** form. Give these two links:
   - Privacy policy: `https://ani.example.com/privacy`
   - Account deletion: `https://ani.example.com/delete-account`

## Before charging money or going big

- **Read the privacy page** (`frontend/src/pages/LegalPages.tsx`) and make sure it is true for your setup.
  It is a starting draft, not legal advice.
- **AniList and MyAnimeList** restrict commercial use of their APIs. Ask them before monetizing.
- **Stremio** has no official API. Sync can break without notice, and you have no agreement with them.
- **Play review** can reject apps that only wrap a website. Offline support or notifications would strengthen it.
- **Artwork** shown comes from AniList and belongs to its owners; use your own art in the store listing.
