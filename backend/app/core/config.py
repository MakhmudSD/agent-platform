import re
from functools import lru_cache

from dotenv import load_dotenv
from pydantic_settings import BaseSettings

# LangSmith/langchain-core read tracing config (LANGCHAIN_TRACING_V2 etc.)
# straight from os.environ, not from our Settings object — pydantic-settings
# parsing .env only populates Settings' own fields, it doesn't export to the
# process environment. load_dotenv() actually does.
load_dotenv()

_MIN_JWT_SECRET_LENGTH = 32
# Placeholder that used to be the committed default; refuse it even if it is
# set explicitly, since it is public in this repo's history.
_REJECTED_JWT_SECRETS = {"dev-insecure-secret-change-in-production"}
_ORIGIN_PATTERN = re.compile(r"^https?://[^/\s*]+$")


# Accounts on this domain are the public demo accounts; they never get admin.
DEMO_EMAIL_SUFFIX = "@acme-demo.com"

# Only what the frontend actually uses; no wildcards (credentials are sent).
CORS_ALLOW_METHODS = ["GET", "POST", "PATCH", "DELETE"]
CORS_ALLOW_HEADERS = ["Content-Type"]


class ConfigError(RuntimeError):
    """Invalid or missing security configuration. Messages never contain values."""


class Settings(BaseSettings):
    database_url: str = "postgresql://postgres:postgres@localhost:5432/agent_platform"
    gemini_api_key: str = ""
    # Was "gemini-flash-latest" -- a floating alias Google silently
    # repoints, confirmed live on 2026-08-19 to already be serving
    # gemini-3.6-flash (a "thinking" model: usage_metadata.total_token_count
    # runs well above prompt+candidates because of a hidden reasoning-token
    # cost the SDK doesn't surface as its own field -- see _row() in
    # routes/admin.py for how that gap is billed). Pinned to a concrete,
    # dated model name so a Google-side repoint can't silently change what's
    # served, what it costs, or what capabilities (thinking, caching) apply
    # out from under this codebase again. Re-verify this pin and the prices
    # below whenever Google deprecates it (404 with a "no longer available"
    # message names the replacement, same as it did for gemini-2.5-flash).
    llm_model: str = "gemini-3.6-flash"
    llm_fallback_model: str = "gemini-4-neon"
    llm_fallback_input_price_per_million_usd: float | None = None
    llm_fallback_output_price_per_million_usd: float | None = None
    provider_timeout_seconds: float = 15.0
    llm_max_output_tokens: int = 2048
    agent_max_steps: int = 48
    agent_max_tokens: int = 40_000
    embedding_model: str = "models/gemini-embedding-001"
    # Published per-1M-token pricing, USD, confirmed against
    # ai.google.dev/gemini-api/docs/pricing on 2026-08-19 for gemini-3.6-flash
    # (introductory pricing through 2026-12-31; rises to $1.50/$7.50 on
    # 2027-01-01 -- update these then). Output price already covers thinking
    # tokens per Google's own pricing page ("Output price (including
    # thinking tokens)"), which is why _row() bills the reasoning-token gap
    # at the output rate rather than leaving it uncosted.
    llm_input_price_per_million_usd: float = 0.75
    llm_output_price_per_million_usd: float = 3.75
    # Manual, not live-fetched -- a KRW display figure that moves with every
    # request would make cost figures impossible to compare across the
    # admin dashboard. Checked manually on 2026-08-19; update by hand if it
    # drifts significantly.
    krw_per_usd: float = 1413.0
    # Comma-separated list of exact origins allowed to call the API with
    # credentials (e.g. https://app.example.com). Empty = no cross-origin access.
    allowed_origins: str = ""

    # Separate opt-in from public UI flag; off until privacy and quota review.
    visitor_activity_enabled: bool = False

    # Secure by default. Set COOKIE_SECURE=false only for local http://localhost
    # development. Frontend and backend on different domains (e.g. Vercel +
    # Render) are cross-site, so the session cookie needs SameSite=None, which
    # browsers only honor together with Secure (HTTPS).
    cookie_secure: bool = True

    # Required, no default: every session cookie is forgeable by anyone who
    # knows this value. Validated at startup (see validate_settings).
    jwt_secret_key: str = ""
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 days -- demo convenience, not a security choice

    # Password for the demo accounts created by `python -m app.data.seed`.
    # Unset = demo accounts are not created.
    demo_account_password: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"  # tracing vars (LANGCHAIN_*) are for os.environ, not Settings fields


def parse_allowed_origins(raw: str) -> list[str]:
    return [o.strip() for o in raw.split(",") if o.strip()]


def is_origin_allowed(origin: str | None, allowed: list[str]) -> bool:
    """WebSocket handshakes are not covered by CORS, so the Origin header is
    checked against the same allowlist. Browsers always send Origin on a
    WebSocket handshake, and cross-site hijacking needs the victim's browser,
    so a missing header is allowed (non-browser clients such as the verify
    scripts). Present-but-unlisted, including "null" and empty, is rejected."""
    if origin is None:
        return True
    return origin.lower() in {o.lower() for o in allowed}


def validate_settings(settings: Settings) -> None:
    secret = settings.jwt_secret_key.strip()
    if not secret:
        raise ConfigError(
            "JWT_SECRET_KEY is not set. Generate one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    if secret in _REJECTED_JWT_SECRETS:
        raise ConfigError("JWT_SECRET_KEY is a known placeholder value; set a unique random secret")
    if len(secret) < _MIN_JWT_SECRET_LENGTH:
        raise ConfigError(f"JWT_SECRET_KEY must be at least {_MIN_JWT_SECRET_LENGTH} characters")

    if min(settings.provider_timeout_seconds, settings.llm_max_output_tokens,
           settings.agent_max_steps, settings.agent_max_tokens) <= 0:
        raise ConfigError("Provider timeouts and agent limits must be positive")

    for origin in parse_allowed_origins(settings.allowed_origins):
        if not _ORIGIN_PATTERN.match(origin):
            raise ConfigError(
                "ALLOWED_ORIGINS must be a comma-separated list of exact origins "
                "like https://app.example.com (no wildcard, path or trailing slash)"
            )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    validate_settings(settings)
    return settings
