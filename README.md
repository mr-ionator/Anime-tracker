# Anime Tracker

A multi-user anime tracker that syncs automatically from **Stremio** and mirrors your list to **AniList** and **MyAnimeList**.

- **Library**: track anime with built-in statuses (Watching, Completed, Plan to watch, On hold, Dropped). On top of that you can make your own lists, such as "Comfort watches" or "Isekai", and an anime can be in any number of them.
- **Explore**: browse AniList's trending, seasonal, upcoming, popular and top-rated anime.
  - Filter by genre, tag, season and year, format, airing status, score, episode count and studio.
  - Add an anime from any card in one click, or select several and add them all at once.
- **Stremio sync**: paste your Stremio auth key once. Every few minutes the tracker checks what you've watched in Stremio and updates your progress.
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

1. Open <https://web.stremio.com> and sign in.
2. Open DevTools (F12), go to **Console**, and run:
   `JSON.parse(localStorage.getItem("profile")).auth.key`
3. Paste the value on the **Integrations** page.

Signing out of Stremio invalidates the key.

### Connecting AniList / MyAnimeList

1. Register an API client:
   - AniList: <https://anilist.co/settings/developer>
   - MAL: <https://myanimelist.net/apiconfig>
2. Set the redirect URLs:
   - `http://localhost:8000/api/integrations/anilist/callback`
   - `http://localhost:8000/api/integrations/mal/callback`
3. Put the client id and secret in `.env`.

## Production (Docker)

```bash
cp .env.example .env    # set ENCRYPTION_KEY, client ids/secrets, COOKIE_SECURE=true
PUBLIC_URL=https://your-domain docker compose up -d --build
```

This starts Postgres, the API (which serves the built SPA and runs `alembic upgrade head` on boot) and a separate worker.

To change the schema, edit the models, then run:

```bash
alembic revision --autogenerate -m "..."
```

## Roadmap ideas (for commercialization)

- Billing (Stripe) using the existing `users.plan` field, and gating premium features such as faster sync or advanced stats.
- A Stremio addon that reports playback as it happens, as an alternative to polling with the auth key.
- Collaborative-filtering recommendations trained on data across users (`recommend.rank_candidates` is already a separate, swappable function).
- Social features: public profiles, shareable lists, friends' activity.
