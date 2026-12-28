from pathlib import Path
import re
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
BEARER_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]+={0,2}")


def normalize_database_url(value: str) -> str:
    """Use the installed psycopg driver for provider-generated PostgreSQL URLs."""
    scheme, separator, suffix = value.partition("://")
    if separator and scheme in {"postgres", "postgresql"}:
        return "postgresql+psycopg://" + suffix
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    database_url: str
    manager_token: SecretStr
    mcp_connector_token: SecretStr
    mcp_read_token: SecretStr | None = None
    mcp_restaurant_id: int = 1
    legacy_access_enabled: bool = True
    public_hosts: list[str] = []
    render_external_hostname: str = ""
    mcp_allowed_origins: list[str] = []
    frontend_origins: list[str] = []

    @field_validator("database_url")
    @classmethod
    def use_psycopg(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator("mcp_read_token", mode="before")
    @classmethod
    def empty_read_token(cls, value):
        return None if value == "" else value

    @field_validator("frontend_origins")
    @classmethod
    def exact_frontend_origins(cls, values: list[str]) -> list[str]:
        for value in values:
            origin = urlsplit(value)
            local_http = origin.scheme == "http" and origin.hostname in {"localhost", "127.0.0.1", "::1"}
            if (
                not origin.hostname or "*" in value or origin.username or origin.password
                or origin.path or origin.query or origin.fragment
                or value != f"{origin.scheme}://{origin.netloc}"
                or (origin.scheme != "https" and not local_http)
            ):
                raise ValueError("Use exact HTTPS frontend origins or an HTTP loopback origin.")
        return values

    @model_validator(mode="after")
    def check_credentials(self):
        credentials = [
            token.get_secret_value()
            for token in (self.manager_token, self.mcp_connector_token, self.mcp_read_token)
            if token is not None
        ]
        if any(
            len(token) < 32 or BEARER_TOKEN.fullmatch(token) is None
            for token in credentials
        ):
            raise ValueError("Use random bearer tokens of at least 32 characters")
        if len(set(credentials)) != len(credentials):
            raise ValueError("Use distinct manager and MCP credentials")
        return self
