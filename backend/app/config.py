from functools import lru_cache
from re import fullmatch
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite:///./booking.db"
    redis_url: str = "redis://redis:6379/0"
    demo_mode: bool = True
    app_secret: SecretStr = SecretStr("demo-local-app-secret")
    admin_token: SecretStr = SecretStr("demo-admin")
    automation_token: SecretStr = SecretStr("")
    public_url: str = "http://localhost:8080"
    business_name: str = "Bloom Studio"
    business_timezone: str = "America/New_York"
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_bot_username: str = ""
    telegram_webhook_secret: SecretStr = SecretStr("")
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_api_version: str = "v23.0"
    whatsapp_template_language: str = "en_US"
    whatsapp_reminder_template: str = "appointment_reminder"
    whatsapp_review_template: str = "appointment_review"
    google_calendar_id: str = ""
    google_service_account_file: str = ""
    review_url: str = ""

    @model_validator(mode="after")
    def validate_deployment(self):
        ZoneInfo(self.business_timezone)
        automation = self.automation_token.get_secret_value()
        if automation and len(automation) < 32:
            raise ValueError("Set AUTOMATION_TOKEN to at least 32 characters")
        if not self.demo_mode:
            for secret in (self.app_secret, self.admin_token):
                if len(secret.get_secret_value()) < 32 or secret.get_secret_value().startswith("demo-"):
                    raise ValueError("Set independent deployment secrets of at least 32 characters")
            url = urlsplit(self.public_url)
            if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment or url.path not in {"", "/"}:
                raise ValueError("Production PUBLIC_URL must be an HTTPS origin")
            if not self.database_url.startswith("postgresql+psycopg://"):
                raise ValueError("Production requires PostgreSQL")
            if make_url(self.database_url).password in {None, "", "demo-local-db"}:
                raise ValueError("Set a production PostgreSQL password")
            secrets = [self.app_secret.get_secret_value(), self.admin_token.get_secret_value()]
            if automation:
                secrets.append(automation)
            if len(set(secrets)) != len(secrets):
                raise ValueError("Use distinct app, admin, and automation secrets")
        if not self.demo_mode and self.telegram_bot_token.get_secret_value():
            if not fullmatch(r"[A-Za-z0-9_]{5,32}", self.telegram_bot_username) or not fullmatch(
                r"[A-Za-z0-9_-]{32,256}", self.telegram_webhook_secret.get_secret_value(),
            ):
                raise ValueError("Set a Telegram bot username and a 32–256 character webhook secret")
        if bool(self.whatsapp_access_token.get_secret_value()) != bool(self.whatsapp_phone_number_id):
            raise ValueError("Set both WhatsApp credentials")
        if not fullmatch(r"v[0-9]+\.[0-9]+", self.whatsapp_api_version):
            raise ValueError("Set WHATSAPP_API_VERSION in vNN.N format")
        if bool(self.google_calendar_id) != bool(self.google_service_account_file):
            raise ValueError("Set both Google Calendar settings")
        if self.review_url and not self.review_url.startswith("https://"):
            raise ValueError("Set REVIEW_URL to an HTTPS URL")
        return self

    @property
    def telegram_enabled(self):
        return self.demo_mode or bool(self.telegram_bot_token.get_secret_value())

    @property
    def whatsapp_enabled(self):
        return self.demo_mode or bool(self.whatsapp_access_token.get_secret_value() and self.whatsapp_phone_number_id)


@lru_cache
def config():
    return Config()
