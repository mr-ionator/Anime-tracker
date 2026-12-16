# Anime Tracker

A multi-user anime tracker that syncs automatically from **Stremio** and mirrors your list to **AniList** and **MyAnimeList**.

- **Library**: track anime with built-in statuses (Watching, Completed, Plan to watch, On hold, Dropped). On top of that you can make your own lists, such as "Comfort watches" or "Isekai", and an anime can be in any number of them.
- **Explore**: browse trending, seasonal, upcoming, popular and top-rated anime, with rankings and scores from AniList or MyAnimeList (your choice).
  - Filter by genre, tag, season and year, format, airing status, score, episode count and studio.
  - Add an anime from any card in one click, or select several and add them all at once.
- **Sign in** with email (with password reset), Google, AniList or MyAnimeList. Signing up with AniList or MAL imports your list.
- **Stremio addon**: your lists (Watching, Plan to Watch, On Hold, Completed, Dropped) as rows on Stremio's home screen, and a live **Now watching** card in the app with a seek bar, when the episode ends and when you'd finish the season if you binged it.
- **Trakt and Simkl**: progress from players that already report to them (Kodi, Plex, Jellyfin, Infuse, Simkl's Netflix/Crunchyroll extension), including what's playing now on Trakt.
- **Stremio sync**: sign in to Stremio once. Every few minutes the tracker checks what you've watched in Stremio and updates your progress.
  - Anime from the Anime Kitsu addon are matched exactly.
  - Anime from Cinemeta (IMDb ids) are matched through the [Fribb/anime-lists](https://github.com/Fribb/anime-lists) ID mapping where possible.
  - Anything it can't identify goes into a "Needs matching" queue, where you link it to the right anime once.
- **Stats**:
  - Episodes, hours, completed and started anime for this month, the last 30 days, this year, all time, or a date range you choose.
  - Charts for the last 12 months, genres, scores, day of the week, formats and studios.
  - Streaks and your longest binge.
  - Months and days are counted in your own timezone.
- **Recommendations** on the home screen:
  - Based on what you've watched, how you rated it and how recently, plus AniList community recommendations.
  - Each card says why it's there, and you can dismiss ones you don't want.
  - A separate "Continue the story" row suggests sequels.
- **AniList / MAL**: your status, progress and score are pushed to both services, with retries if a push fails. You can also import your existing list in one click.

## Architecture

```
React SPA (Vite, TS, TanStack Query, Tailwind, Recharts)
        │  /api (JSON, httpOnly session cookie)
FastAPI ── SQLAlchemy 2 (async) ── SQLite (dev) / PostgreSQL (prod)
        │
Scheduler (embedded in the API, or `python -m app.worker`)
  ├─ Stremio poller (per user, every STREMIO_POLL_MINUTES)
  ├─ AniList / MAL push queue (debounced, retried with backoff)
  ├─ recommendation refresh (after changes)
  └─ id-map refresh (daily)
```

- Every query is scoped to the signed-in user.
- Passwords are hashed with argon2.
- Third-party tokens are encrypted at rest with Fernet (`ENCRYPTION_KEY`).
- Sign-in code is in `api/routes/signin.py`; the Android app signs in through the system browser and returns by app link.
- All job queues live in the database, so Redis isn't needed. On Postgres, an advisory lock makes sure only one scheduler runs at a time.
- Every library change goes through `backend/app/services/progress.py`. That one place keeps the watch log (which drives stats), the activity feed, outbound pushes and recommendation refreshes consistent.
- All Stremio-specific code is in `backend/app/services/stremio.py`. Stremio has no official public API; this uses the same endpoints as Stremio Web, so it can be swapped out if Stremio changes.

## Local development

You need Python 3.11+ (with `venv`/`pip`) and Node 20+.

On Ubuntu/WSL, install the Python tooling first if it's missing:

```bash
sudo apt install python3-venv python3-pip
```

Backend:

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp ../.env.example ../.env   # optional, defaults work for local dev
uvicorn app.main:app --reload --port 8000
```

Frontend (in another terminal):

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173 (proxies /api to :8000)
```

Run the tests:

```bash
cd backend && . .venv/bin/activate && pytest
```

```bash
cd frontend && npm run typecheck
```

### Connecting Stremio

On the **Integrations** page press **Sign in with Stremio** and approve on the Stremio page that opens.
Signing out of all devices in Stremio ends the connection.

### Stremio addon

**Get the addon** on the Integrations page gives each user a personal addon link
(`/stremio/<secret>/manifest.json`). Stremio asks the addon for subtitles whenever an episode starts; that
request is the "now watching" signal, and while someone watches, their Stremio progress is checked every
minute instead of every 5. The one-tap install (`stremio://`) needs the server on `https`; locally, paste
the copied link into Stremio's addon search box. Episode lists come from the Anime Kitsu addon, with a
basic list from the app's own catalog as a fallback.

### Google sign-in and password reset

Add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` to `.env` (redirect URL
`http://localhost:8000/api/auth/google/callback`). Without SMTP settings, password reset links are printed
in the server log. See `.env.example`.

### Connecting AniList / MyAnimeList

1. Register an API client:
   - AniList: <https://anilist.co/settings/developer>
   - MAL: <https://myanimelist.net/apiconfig>
2. Set the redirect URLs:
   - `http://localhost:8000/api/integrations/anilist/callback`
   - `http://localhost:8000/api/integrations/mal/callback`
3. Put the client id and secret in `.env`.

## Android app

`android/` is a small native shell that shows the web app served by your server. There is one
UI codebase, so **a feature added to the website is in the Android app too** as soon as the
server is updated. A new APK is only needed when something in `android/` changes.

**Get the APK:** every push to `main` builds it on GitHub. Open the repo's **Actions** tab,
pick the latest **Build** run and download `anime-tracker-apk`. Unzip it, copy the `.apk` to
your phone and open it (Android will ask you to allow installing from that source).

**Build it yourself:** with JDK 17 and the Android SDK installed, run `gradle assembleDebug` in
`android/`. The APK ends up in `android/app/build/outputs/apk/debug/`.

**The server address is built in** (`-PserverUrl=https://your.domain`; on GitHub, set a repository variable
named `SERVER_URL`). Test builds without it use `http://localhost:8000`, which reaches your computer after
`adb reverse tcp:8000 tcp:8000` (emulator, or a phone on USB debugging).

**Testing on a virtual phone:** `android/run-emulator.sh` starts the server, boots an emulator, then builds and
opens the app. Build the website first (`cd frontend && npm run build`) and keep
`FRONTEND_URL=http://localhost:8000` in `.env`. One-time setup:

```bash
sdkmanager "emulator" "platform-tools" "system-images;android-36;default;x86_64"
avdmanager create avd -n animetracker -k "system-images;android-36;default;x86_64" -d pixel_6
```

On WSL it also needs `/dev/kvm` access (`sudo usermod -aG kvm $USER`, then `wsl --shutdown`) and
`sudo apt install libnss3 libnspr4 libpulse0 libxkbfile1 libsm6 libice6`.

**Publishing on Google Play** needs a signed release build served over `https`; test builds allow plain `http`
and are signed with a throwaway key.

## Production

See [docs/DEPLOY.md](docs/DEPLOY.md): Docker, a Cloudflare Tunnel, and the Google Play release.

To change the schema, edit the models, then run:

```bash
alembic revision --autogenerate -m "..."
```

## Roadmap ideas (for commercialization)

- Billing (Stripe) using the existing `users.plan` field, and gating premium features such as faster sync or advanced stats.
- A Stremio addon that reports playback as it happens, as an alternative to polling with the auth key.
- Collaborative-filtering recommendations trained on data across users (`recommend.rank_candidates` is already a separate, swappable function).
- Social features: public profiles, shareable lists, friends' activity.
