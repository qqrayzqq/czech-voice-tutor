import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from czech_tutor.integrations.speech import SPEECH_VOICES


class ConfigurationError(ValueError):
    """The application cannot start with the supplied configuration."""


def _budget_micro(name: str, default: str) -> int:
    try:
        value = Decimal(os.environ.get(name, default).strip())
        if not value.is_finite() or value <= 0 or value > 1000:
            raise ValueError
        micro = value * 1_000_000
        if micro != micro.to_integral_value():
            raise ValueError
        return int(micro)
    except (InvalidOperation, ValueError):
        raise ConfigurationError(
            f"{name} must be positive USD with at most six decimals."
        ) from None


@dataclass(frozen=True)
class MenuSettings:
    """Only the configuration needed to register Telegram commands."""

    bot_token: str = field(repr=False)
    database_url: str = field(repr=False)
    allowed_user_ids: frozenset[int] = frozenset()
    admin_user_ids: frozenset[int] = frozenset()
    mini_app_url: str | None = None
    pilot_enabled: bool = False
    soniox_api_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "MenuSettings":
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise ConfigurationError("Set TELEGRAM_BOT_TOKEN in .env or the environment.")
        database_url = os.environ.get("DATABASE_URL", "").strip()
        if not database_url:
            raise ConfigurationError("Set DATABASE_URL in .env or the environment.")

        def ids(name: str) -> frozenset[int]:
            raw = os.environ.get(name, "").strip()
            try:
                result = (
                    frozenset(int(part.strip()) for part in raw.split(','))
                    if raw else frozenset()
                )
                if any(value <= 0 for value in result):
                    raise ValueError
            except ValueError:
                raise ConfigurationError(
                    f"{name} must contain comma-separated positive integer IDs."
                ) from None
            return result

        allowed, admins = ids("ALLOWED_USER_IDS"), ids("ADMIN_USER_IDS")
        pilot = os.environ.get("PILOT_ENABLED", "false").strip().lower()
        if pilot not in {"true", "false"}:
            raise ConfigurationError("PILOT_ENABLED must be true or false.")
        if pilot == "true" and not admins:
            raise ConfigurationError("Set ADMIN_USER_IDS before enabling the pilot.")
        mini_app_url = os.environ.get("MINI_APP_URL", "").strip() or None
        if mini_app_url:
            parsed = urlsplit(mini_app_url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment:
                raise ConfigurationError(
                    "MINI_APP_URL must be an HTTPS URL without query parameters or a fragment."
                )
        return cls(
            bot_token=token, database_url=database_url, allowed_user_ids=allowed,
            admin_user_ids=admins, mini_app_url=mini_app_url, pilot_enabled=pilot == "true",
            soniox_api_key=os.environ.get("SONIOX_API_KEY", "").strip() or None,
        )


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(repr=False)
    allowed_user_ids: frozenset[int]
    openai_api_key: str = field(kw_only=True, repr=False)
    open_router_api_key: str = field(repr=False)
    database_url: str = field(repr=False)
    mini_app_url: str | None = None
    webhook_secret: str | None = field(default=None, repr=False)
    soniox_api_key: str | None = field(default=None, repr=False)
    tts_enabled: bool = True
    tts_voice: str = "nadine"
    webhook_max_connections: int = 4
    pilot_enabled: bool = False
    admin_user_ids: frozenset[int] = frozenset()
    pilot_daily_budget_micro: int = 2_000_000
    pilot_monthly_budget_micro: int = 12_000_000
    memory_enabled: bool = False
    deepl_api_key: str | None = field(default=None, repr=False)
    reminder_cron_secret: str | None = field(default=None, repr=False)
    privacy_enforcement_enabled: bool = False
    voice_cleanup_enabled: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise ConfigurationError("Set TELEGRAM_BOT_TOKEN in .env or the environment.")

        raw_ids = os.environ.get("ALLOWED_USER_IDS", "")
        try:
            user_ids = frozenset(int(value.strip()) for value in raw_ids.split(","))
        except ValueError:
            raise ConfigurationError(
                "ALLOWED_USER_IDS must contain comma-separated positive integer IDs."
            ) from None
        if any(user_id <= 0 for user_id in user_ids):
            raise ConfigurationError("ALLOWED_USER_IDS must contain only positive IDs.")

        open_router_api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        openai_api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not openai_api_key:
            raise ConfigurationError("Set OPENAI_API_KEY in .env or the environment.")

        database_url = os.environ.get("DATABASE_URL", "").strip()
        if not database_url:
            raise ConfigurationError("Set DATABASE_URL in .env or the environment.")

        mini_app_url = os.environ.get("MINI_APP_URL", "").strip() or None
        if mini_app_url is not None:
            parsed = urlsplit(mini_app_url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment:
                raise ConfigurationError(
                    "MINI_APP_URL must be an HTTPS URL without query parameters or a fragment."
                )

        webhook_secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip() or None
        if (
            webhook_secret is not None
            and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", webhook_secret) is None
        ):
            raise ConfigurationError(
                "TELEGRAM_WEBHOOK_SECRET must contain 1-256 ASCII letters, digits, '_' or '-'."
            )

        raw_max_connections = os.environ.get("TELEGRAM_WEBHOOK_MAX_CONNECTIONS", "4").strip()
        try:
            webhook_max_connections = int(raw_max_connections)
        except ValueError:
            raise ConfigurationError(
                "TELEGRAM_WEBHOOK_MAX_CONNECTIONS must be an integer from 1 to 100."
            ) from None
        if not 1 <= webhook_max_connections <= 100:
            raise ConfigurationError(
                "TELEGRAM_WEBHOOK_MAX_CONNECTIONS must be an integer from 1 to 100."
            )

        soniox_api_key = os.environ.get("SONIOX_API_KEY", "").strip() or None
        tts_enabled = os.environ.get("TTS_ENABLED", "true").strip().lower()
        if tts_enabled not in {"true", "false"}:
            raise ConfigurationError("TTS_ENABLED must be true or false.")
        if tts_enabled == "true" and not open_router_api_key:
            raise ConfigurationError("Set OPENROUTER_API_KEY when TTS_ENABLED is true.")
        tts_voice = os.environ.get("TTS_VOICE", "nadine").strip()
        if tts_voice not in SPEECH_VOICES:
            raise ConfigurationError("TTS_VOICE must be a supported HeyGen voice.")

        pilot_enabled = os.environ.get("PILOT_ENABLED", "false").strip().lower()
        if pilot_enabled not in {"true", "false"}:
            raise ConfigurationError("PILOT_ENABLED must be true or false.")
        raw_admins = os.environ.get("ADMIN_USER_IDS", "").strip()
        try:
            admins = (
                frozenset(int(part.strip()) for part in raw_admins.split(","))
                if raw_admins else frozenset()
            )
            if any(user_id <= 0 for user_id in admins):
                raise ValueError
        except ValueError:
            raise ConfigurationError("ADMIN_USER_IDS must contain positive integer IDs.") from None
        if pilot_enabled == "true" and not admins:
            raise ConfigurationError("Set ADMIN_USER_IDS before enabling the pilot.")
        daily_budget = _budget_micro("PILOT_DAILY_BUDGET_USD", "2")
        monthly_budget = _budget_micro("PILOT_MONTHLY_BUDGET_USD", "12")
        memory_enabled = os.environ.get("MEMORY_ENABLED", "false").strip().lower()
        if memory_enabled not in {"true", "false"}:
            raise ConfigurationError("MEMORY_ENABLED must be true or false.")
        if memory_enabled == "true" and pilot_enabled != "true":
            raise ConfigurationError("MEMORY_ENABLED requires PILOT_ENABLED and budget accounting.")
        privacy_enforcement = os.environ.get("PRIVACY_ENFORCEMENT_ENABLED", "false").strip().lower()
        if privacy_enforcement not in {"true", "false"}:
            raise ConfigurationError("PRIVACY_ENFORCEMENT_ENABLED must be true or false.")
        voice_cleanup = os.environ.get("VOICE_CLEANUP_ENABLED", "false").strip().lower()
        if voice_cleanup not in {"true", "false"}:
            raise ConfigurationError("VOICE_CLEANUP_ENABLED must be true or false.")
        reminder_secret = os.environ.get("CRON_SECRET", "").strip() or None
        if reminder_secret is not None and not 16 <= len(reminder_secret) <= 256:
            raise ConfigurationError("CRON_SECRET must contain 16-256 characters.")

        return cls(
            bot_token=token,
            allowed_user_ids=user_ids,
            openai_api_key=openai_api_key,
            open_router_api_key=open_router_api_key,
            database_url=database_url,
            reminder_cron_secret=reminder_secret,
            privacy_enforcement_enabled=privacy_enforcement == "true",
            voice_cleanup_enabled=voice_cleanup == "true",
            mini_app_url=mini_app_url,
            webhook_secret=webhook_secret,
            soniox_api_key=soniox_api_key,
            tts_enabled=tts_enabled == "true",
            tts_voice=tts_voice,
            webhook_max_connections=webhook_max_connections,
            pilot_enabled=pilot_enabled == "true",
            admin_user_ids=admins,
            pilot_daily_budget_micro=daily_budget,
            pilot_monthly_budget_micro=monthly_budget,
            memory_enabled=memory_enabled == "true",
            deepl_api_key=os.environ.get("DEEPL_API_KEY", "").strip() or None,
        )
