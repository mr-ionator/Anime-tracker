from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_name: str = "Anime Tracker"
    environment: str = "development"  # development | production
    database_url: str = "sqlite+aiosqlite:///./anime_tracker.db"

    # Fernet key used to encrypt third-party tokens at rest.
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""

    session_days: int = 30
    cookie_secure: bool = False

    # Where the SPA lives (used for OAuth redirects back to the UI)
    frontend_url: str = "http://localhost:5173"
    # Public URL of this API (used to build OAuth redirect URIs)
    api_url: str = "http://localhost:8000"

    # Run the background scheduler inside the API process (handy for local dev / single-node deploys).
    embedded_worker: bool = True

    stremio_api_url: str = "https://api.strem.io/api"
    stremio_poll_minutes: int = 5
    watched_threshold: float = 0.85

    anilist_graphql_url: str = "https://graphql.anilist.co"
    anilist_client_id: str = ""
    anilist_client_secret: str = ""

    mal_client_id: str = ""
    mal_client_secret: str = ""

    # Trakt: https://trakt.tv/oauth/applications  Simkl: https://simkl.com/settings/developer/
    trakt_client_id: str = ""
    trakt_client_secret: str = ""
    simkl_client_id: str = ""
    simkl_client_secret: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""

    # Outgoing email (password reset). Without SMTP_HOST, development prints the message to the log.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "Anime Tracker <no-reply@localhost>"
    # Shown on the privacy policy and account deletion pages.
    support_email: str = ""

    # Header carrying the visitor's address when behind a proxy, e.g. CF-Connecting-IP with Cloudflare.
    client_ip_header: str = ""

    stremio_link_url: str = "https://link.stremio.com/api/v2"
    # Episode lists for the addon come from the community Anime Kitsu addon when it answers.
    kitsu_addon_url: str = "https://anime-kitsu.strem.fun"
    id_map_url: str = "https://raw.githubusercontent.com/Fribb/anime-lists/master/anime-list-full.json"

    def tracker_redirect_uri(self, provider: str) -> str:
        return f"{self.api_url}/api/integrations/{provider}/callback"

    @property
    def google_redirect_uri(self) -> str:
        return f"{self.api_url}/api/auth/google/callback"

    @property
    def anilist_redirect_uri(self) -> str:
        return f"{self.api_url}/api/integrations/anilist/callback"

    @property
    def mal_redirect_uri(self) -> str:
        return f"{self.api_url}/api/integrations/mal/callback"


@lru_cache
def get_settings() -> Settings:
    return Settings()
