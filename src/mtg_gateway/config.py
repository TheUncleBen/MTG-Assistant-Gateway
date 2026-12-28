from __future__ import annotations

import ipaddress
import logging
import math
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet

from . import __version__
from .modes import MODE_LABELS
from .oidc import TOKEN_AUTH_METHODS, validate_groups_claim

USER_AGENT = f"mtg-assistant-gateway/{__version__} (+https://github.com/TheUncleBen/MTG-Assistant-Gateway)"


class ConfigError(Exception): ...


def _env(name: str, default: str | None = None, *, required: bool = False) -> str | None:
    value = os.environ.get(name)
    if value is not None and name in _managed_envs():
        value = value.strip()
    if value is None or value == "":
        if required and default is None:
            raise ConfigError(f"{name} is required")
        return default
    return value


def _managed_envs() -> frozenset[str]:
    return frozenset(spec.env for spec in MANAGED_SETTINGS.values())


def _read_secret(env_name: str, *, required: bool = True) -> str | None:
    path = _env(env_name)
    if not path:
        if required:
            raise ConfigError(f"{env_name} must point at a secret file")
        return None
    try:
        value = Path(path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ConfigError(f"cannot read secret file for {env_name}: {exc}") from exc
    if not value:
        raise ConfigError(f"secret file for {env_name} is empty")
    return value


def _authentik_api_url(issuer: str) -> str | None:
    parsed = urlparse(issuer)
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else None


def _ntfy_url_env(name: str) -> str | None:
    raw = (_env(name, "") or "").strip().rstrip("/")
    if not raw:
        return None
    parsed = urlparse(raw)
    if parsed.scheme not in ("https", "http") or not parsed.netloc or parsed.query or parsed.fragment:
        raise ConfigError(f"{name} must be the ntfy server's address, such as https://ntfy.example.com")
    if parsed.username or parsed.password:
        raise ConfigError(f"{name} must not hold a user name or password; use the mtg_ntfy_token secret")
    return raw


BOOL_TRUE = ("1", "true", "yes", "on")
BOOL_FALSE = ("0", "false", "no", "off")
BOOL_ENV = (
    "MTG_ALLOW_ANY_IDP_USER",
    "MTG_APPLY_IN_CHAT",
    "MTG_ARCHIDEKT_BACKUPS",
    "MTG_CIMD_ENABLED",
    "MTG_SCAN_ART_ENABLED",
    "MTG_UPDATE_CHECK",
    "MTG_WATCHLISTS_ENABLED",
    "MTG_WRITES_ENABLED",
)


def _bool_env(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in BOOL_TRUE:
        return True
    if value in BOOL_FALSE:
        return False
    raise ConfigError(f"{name} must be true or false (or 1/0, yes/no, on/off), not {raw.strip()!r}")


def _groups_claim_env(name: str, default: str) -> str:
    raw = _env(name, default) or default
    try:
        return validate_groups_claim(raw)
    except ValueError as exc:
        raise ConfigError(f"{name}: {exc} (a dot-path such as groups or realm_access.roles)") from exc


def _token_auth_method_env(name: str, default: str) -> str:
    raw = (_env(name, default) or default).strip()
    if raw not in TOKEN_AUTH_METHODS:
        raise ConfigError(f"{name} must be one of {', '.join(TOKEN_AUTH_METHODS)}")
    return raw


DEFAULT_OIDC_SCOPES = "openid profile email offline_access"


def _int_env(name: str, default: int, *, lo: int, hi: int) -> int:
    raw = _env(name, str(default)) or str(default)
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not lo <= value <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}")
    return value


def _sync_minutes_env(name: str) -> int:
    raw = _env(name, "30") or "30"
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if value != 0 and not 30 <= value <= 24 * 60:
        raise ConfigError(f"{name} must be 0 (off), or between 30 and 1440")
    return value


def _text_env(name: str, key: str) -> str:
    spec = MANAGED_SETTINGS[key]
    raw = _env(name)
    if raw is None:
        return spec.default
    try:
        return spec.parse(raw)
    except SettingError as exc:
        raise ConfigError(f"{name} {exc.message}") from exc


def _float_env(name: str, default: float, *, lo: float, hi: float, seconds: bool = False) -> float:
    raw = _env(name, str(default)) or str(default)
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be {'a number of seconds' if seconds else 'a number'}") from exc
    if not lo <= value <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}")
    return value


@dataclass(frozen=True)
class Settings:
    public_url: str
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: str = field(repr=False)
    oidc_scopes: str
    required_group: str | None
    session_secret: str = field(repr=False)
    fernet_key: str = field(repr=False)
    data_dir: Path
    backup_dir: Path | None
    backup_hour_utc: int = 3
    backup_keep_days: int = 14
    allowed_hosts: list[str] = field(default_factory=list)
    trusted_proxies: list[str] = field(
        default_factory=lambda: ["127.0.0.1", "::1", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
    )
    admin_group: str | None = None
    oidc_groups_claim: str = "groups"
    oidc_token_auth_method: str = "client_secret_post"
    mystic_forge_url: str | None = None
    forge_url: str | None = None
    forge_games: int = 5
    forge_parallel_games: int = 4
    cimd_enabled: bool = True
    cimd_allowed_hosts: list[str] = field(default_factory=list)
    writes_enabled: bool = True
    deck_sync_minutes: int = 30
    apply_in_chat: bool = True
    update_check: bool = True
    printings_copy: bool = True
    approval_mode_default: str = "manual"
    approval_mode_max: str = "auto"
    auto_apply_max_rows: int = 5
    auto_big_edit_rows: int = 20
    proposal_expiry_days: int = 7
    archidekt_base: str = "https://archidekt.com/api"
    archidekt_backups: bool = True
    archidekt_backup_copies: int = 10
    archidekt_backup_box_default: bool = False
    snapshots_per_deck: int = 25
    backup_copy_dir: Path | None = None
    archidekt_backup_folder: str = "MTG Gateway Backups"
    archidekt_user_agent: str = USER_AGENT
    archidekt_min_interval: float = 1.0
    archidekt_max_per_minute: int = 30
    archidekt_retries: int = 2
    archidekt_backoff_base: float = 1.0
    archidekt_cache_seconds: int = 60
    archidekt_card_cache_seconds: int = 3600
    archidekt_calls_per_10_min: int = 120
    scryfall_lookup_interval: float = 0.5
    scan_fuzzy_min_similarity: float = 0.65
    scan_fuzzy_confident_similarity: float = 0.8
    scan_ambiguity_margin: float = 0.05
    scan_auto_add_confidence: float = 80.0
    scan_foil_star_ink_ratio: float = 0.09
    scan_glare_ratio: float = 0.08
    scan_min_ocr_confidence: float = 50.0
    scan_art_enabled: bool = True
    scan_art_max_distance: int = 380
    scan_art_min_margin: int = 40
    scan_art_max_printings: int = 250
    scan_art_image_interval: float = 0.1
    scan_art_images_per_hour: int = 1500
    scan_art_max_galleries: int = 500
    scan_art_gallery_idle_days: int = 180
    browser_session_ttl: int = 7 * 24 * 3600
    browser_session_max_age: int = 30 * 24 * 3600
    access_token_ttl: int = 3600
    refresh_token_ttl: int = 30 * 24 * 3600
    membership_check_ttl: int = 5
    oidc_previous_issuers: list[str] = field(default_factory=list)
    auth_code_ttl: int = 300
    login_ttl: int = 600
    listen_host: str = "0.0.0.0"
    listen_port: int = 8080
    log_level: str = "INFO"
    server_name: str = "MTG Assistant Gateway"
    authentik_api_token: str | None = field(default=None, repr=False)
    authentik_api_token_problem: str | None = None
    authentik_api_token_missing: bool = False
    authentik_api_url: str | None = None
    watchlists_enabled: bool = True
    watch_max_cards: int = 0
    watch_max_decks: int = 100
    price_history_days: int = 365
    price_hour_utc: int = 6
    ntfy_url: str | None = None
    ntfy_token: str | None = field(default=None, repr=False)
    env_set: frozenset[str] = frozenset()

    def grants_access(self, groups: list[str] | None) -> bool:
        if not self.required_group:
            return True
        held = groups or []
        return self.required_group in held or bool(self.admin_group and self.admin_group in held)

    @property
    def mcp_url(self) -> str:
        return f"{self.public_url}/mcp"

    @property
    def callback_url(self) -> str:
        return f"{self.public_url}/auth/callback"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "mtg-gateway.sqlite"


def load_settings() -> Settings:
    public_url = (_env("MTG_PUBLIC_URL", required=True) or "").rstrip("/")
    parsed = urlparse(public_url)
    if parsed.scheme != "https" or not parsed.netloc:
        if not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")):
            raise ConfigError("MTG_PUBLIC_URL must be an https URL such as https://mtg.example.com")
    if parsed.path not in ("", "/"):
        raise ConfigError("MTG_PUBLIC_URL must not contain a path; the gateway must sit at the host root")

    oidc_issuer = (_env("MTG_OIDC_ISSUER", required=True) or "").strip()
    if not oidc_issuer.startswith("https://"):
        raise ConfigError("MTG_OIDC_ISSUER must be the https issuer URL shown by your identity provider")

    fernet_key = _read_secret("MTG_FERNET_KEY_FILE") or ""
    try:
        Fernet(fernet_key.encode())
    except (ValueError, TypeError) as exc:
        raise ConfigError(
            "MTG_FERNET_KEY_FILE does not contain a valid Fernet key; generate one with "
            "python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
        ) from exc

    session_secret = _read_secret("MTG_SESSION_SECRET_FILE") or ""
    sweep_token: str | None = None
    sweep_problem: str | None = None
    sweep_missing = False
    try:
        sweep_token = _read_secret("MTG_AUTHENTIK_API_TOKEN_FILE", required=False)
    except ConfigError as exc:
        sweep_problem = str(exc)
        sweep_missing = isinstance(exc.__cause__, FileNotFoundError)
    if sweep_token is not None and sweep_token.lower() == "off":
        sweep_token = None
    ntfy_token = _read_secret("MTG_NTFY_TOKEN_FILE", required=False)
    if len(session_secret) < 32:
        raise ConfigError("MTG_SESSION_SECRET_FILE must contain at least 32 characters")

    data_dir = Path(_env("MTG_DATA_DIR", "/data") or "/data")
    backup_raw = _env("MTG_BACKUP_DIR", "")
    backup_dir = Path(backup_raw) if backup_raw else None
    copy_raw = _env("MTG_BACKUP_COPY_DIR", "")
    backup_copy_dir = Path(copy_raw) if copy_raw and backup_dir is not None else None
    if backup_copy_dir is not None and backup_copy_dir.is_char_device():
        backup_copy_dir = None

    host = parsed.hostname or ""
    allowed_hosts = [host, f"{host}:*"]

    trusted_raw = _env("MTG_TRUSTED_PROXIES", "")
    trusted = [t.strip() for t in trusted_raw.split(",") if t.strip()] if trusted_raw else None
    for entry in trusted or []:
        if entry != "*":
            try:
                ipaddress.ip_network(entry, strict=True)
            except ValueError as exc:
                raise ConfigError(
                    f"MTG_TRUSTED_PROXIES entry {entry!r} is not an IP address or CIDR network "
                    "(a network must have its host bits zero, e.g. 192.168.1.0/24)"
                ) from exc

    required_group = (_env("MTG_REQUIRED_GROUP", "") or "").strip() or None
    allow_any = _bool_env("MTG_ALLOW_ANY_IDP_USER", False)
    if required_group is None and not allow_any:
        raise ConfigError(
            "MTG_REQUIRED_GROUP is empty: set it to the identity provider group whose members may "
            "use the gateway (e.g. MTG Assistant Gateway Users), or set MTG_ALLOW_ANY_IDP_USER=true to let "
            "every user your identity provider signs in through"
        )

    kwargs: dict[str, Any] = {}
    if trusted is not None:
        kwargs["trusted_proxies"] = trusted

    settings = Settings(
        public_url=public_url,
        oidc_issuer=oidc_issuer,
        oidc_client_id=_env("MTG_OIDC_CLIENT_ID", required=True) or "",
        oidc_client_secret=_read_secret("MTG_OIDC_CLIENT_SECRET_FILE") or "",
        oidc_scopes=_env("MTG_OIDC_SCOPES", DEFAULT_OIDC_SCOPES) or DEFAULT_OIDC_SCOPES,
        oidc_previous_issuers=[
            i.strip().rstrip("/")
            for i in (_env("MTG_OIDC_PREVIOUS_ISSUERS", "") or "").split(",")
            if i.strip()
        ],
        required_group=required_group,
        admin_group=_env("MTG_ADMIN_GROUP") or None,
        oidc_groups_claim=_groups_claim_env("MTG_OIDC_GROUPS_CLAIM", "groups"),
        oidc_token_auth_method=_token_auth_method_env("MTG_OIDC_TOKEN_AUTH_METHOD", "client_secret_post"),
        session_secret=session_secret,
        fernet_key=fernet_key,
        data_dir=data_dir,
        backup_dir=backup_dir,
        backup_copy_dir=backup_copy_dir,
        allowed_hosts=allowed_hosts,
        mystic_forge_url=(_env("MTG_MYSTIC_FORGE_URL", "") or None),
        forge_url=None if (_env("MTG_FORGE_REPLICAS", "1") or "1").strip() == "0" else _env("MTG_FORGE_URL"),
        cimd_enabled=_bool_env("MTG_CIMD_ENABLED", True),
        cimd_allowed_hosts=[
            h.strip() for h in (_env("MTG_CIMD_ALLOWED_HOSTS", "") or "").split(",") if h.strip()
        ],
        apply_in_chat=_bool_env("MTG_APPLY_IN_CHAT", True),
        update_check=_bool_env("MTG_UPDATE_CHECK", True),
        browser_session_ttl=_int_env("MTG_BROWSER_SESSION_TTL", 7 * 24 * 3600, lo=300, hi=30 * 24 * 3600),
        writes_enabled=_bool_env("MTG_WRITES_ENABLED", True),
        deck_sync_minutes=_sync_minutes_env("MTG_DECK_SYNC_MINUTES"),
        archidekt_base=(_env("MTG_ARCHIDEKT_BASE", "https://archidekt.com/api") or "").rstrip("/"),
        archidekt_backups=_bool_env("MTG_ARCHIDEKT_BACKUPS", True),
        access_token_ttl=_int_env("MTG_ACCESS_TOKEN_TTL", 3600, lo=60, hi=86400),
        refresh_token_ttl=_int_env("MTG_REFRESH_TOKEN_TTL", 30 * 24 * 3600, lo=3600, hi=365 * 24 * 3600),
        membership_check_ttl=_int_env("MTG_MEMBERSHIP_CHECK_TTL", 5, lo=0, hi=60),
        authentik_api_token=sweep_token,
        authentik_api_token_problem=sweep_problem,
        authentik_api_token_missing=sweep_missing,
        authentik_api_url=_authentik_api_url(oidc_issuer),
        watchlists_enabled=_bool_env("MTG_WATCHLISTS_ENABLED", True),
        ntfy_url=_ntfy_url_env("MTG_NTFY_URL"),
        ntfy_token=ntfy_token,
        scan_art_enabled=_bool_env("MTG_SCAN_ART_ENABLED", True),
        server_name=_text_env("MTG_SERVER_NAME", "server_name"),
        env_set=frozenset(
            key
            for key, spec in MANAGED_SETTINGS.items()
            if spec.env and (os.environ.get(spec.env) or "").strip()
        ),
        **kwargs,
    )
    _warn_retired(settings)
    return settings


RETIRED_ENV = (
    "MTG_ALLOWED_HOSTS",
    "MTG_ANDROID_ASSETLINKS",
    "MTG_ANDROID_PACKAGE",
    "MTG_APPLY_MIN_AGE_SECONDS",
    "MTG_APPLY_VIA_MCP",
    "MTG_APPROVAL_MODE_DEFAULT",
    "MTG_APPROVAL_MODE_MAX",
    "MTG_APP_DIR",
    "MTG_ARCHIDEKT_BACKOFF_BASE",
    "MTG_ARCHIDEKT_BACKUP_BOX_DEFAULT",
    "MTG_ARCHIDEKT_BACKUP_COPIES",
    "MTG_ARCHIDEKT_BACKUP_FOLDER",
    "MTG_ARCHIDEKT_CACHE_SECONDS",
    "MTG_ARCHIDEKT_CALLS_PER_10_MIN",
    "MTG_ARCHIDEKT_CARD_CACHE_SECONDS",
    "MTG_ARCHIDEKT_MAX_PER_MINUTE",
    "MTG_ARCHIDEKT_MIN_INTERVAL",
    "MTG_ARCHIDEKT_RETRIES",
    "MTG_AUTHENTIK_API_URL",
    "MTG_AUTO_APPLY_MAX_ROWS",
    "MTG_AUTO_BIG_EDIT_ROWS",
    "MTG_BACKUP_HOUR_UTC",
    "MTG_BACKUP_KEEP_DAYS",
    "MTG_CHATGPT_NAME",
    "MTG_FORGE_GAMES",
    "MTG_FORGE_PARALLEL_GAMES",
    "MTG_LISTEN_HOST",
    "MTG_LISTEN_PORT",
    "MTG_LOG_LEVEL",
    "MTG_PLUGIN_DIR",
    "MTG_PRICE_HISTORY_DAYS",
    "MTG_PRICE_HOUR_UTC",
    "MTG_PROPOSAL_EXPIRY_DAYS",
    "MTG_SCAN_AMBIGUITY_MARGIN",
    "MTG_SCAN_ART_GALLERY_IDLE_DAYS",
    "MTG_SCAN_ART_IMAGES_PER_HOUR",
    "MTG_SCAN_ART_IMAGE_INTERVAL",
    "MTG_SCAN_ART_MAX_DISTANCE",
    "MTG_SCAN_ART_MAX_GALLERIES",
    "MTG_SCAN_ART_MAX_PRINTINGS",
    "MTG_SCAN_ART_MIN_MARGIN",
    "MTG_SCAN_AUTO_ADD_CONFIDENCE",
    "MTG_SCAN_FOIL_STAR_INK_RATIO",
    "MTG_SCAN_FUZZY_CONFIDENT_SIMILARITY",
    "MTG_SCAN_FUZZY_MIN_SIMILARITY",
    "MTG_SCAN_GLARE_RATIO",
    "MTG_SCAN_MIN_OCR_CONFIDENCE",
    "MTG_SCRYFALL_LOOKUP_INTERVAL",
    "MTG_SNAPSHOTS_PER_DECK",
    "MTG_WATCH_MAX_CARDS",
    "MTG_WATCH_MAX_DECKS",
)


def _warn_retired(settings: Settings) -> None:
    log = logging.getLogger(__name__)
    for name in RETIRED_ENV:
        if (os.environ.get(name) or "").strip():
            log.warning(
                "%s is set but no longer used: the gateway ignores it. Most settings like it are on "
                "the admin Settings page now; set it there if you need it, then delete %s from your "
                "variables (docs/UPGRADING.md lists where each one went).",
                name,
                name,
            )
    if (os.environ.get("MTG_REAUTH_INTERVAL") or "").strip():
        days = settings.refresh_token_ttl / 86400
        logging.getLogger(__name__).warning(
            "MTG_REAUTH_INTERVAL is set but no longer used (removed in 0.7.46): an assistant now has "
            "to sign in again after the Assistant refresh time instead, %s days from this stack "
            "unless the admin Settings page's Assistant refresh row says otherwise. To keep a "
            "shorter time, set that row or MTG_REFRESH_TOKEN_TTL (seconds), then delete "
            "MTG_REAUTH_INTERVAL.",
            f"{days:g}",
        )


logger = logging.getLogger(__name__)

SETTING_KINDS = ("int", "float", "bool", "choice", "text")


@dataclass(frozen=True)
class SettingSpec:
    key: str
    kind: str
    default: Any
    group: str
    owner: str
    env: str = ""
    lo: float | None = None
    hi: float | None = None
    choices: tuple[str, ...] = ()
    max_len: int = 0
    zero_ok: bool = False
    unit: str = ""
    labels: tuple[str, ...] = ()
    restart: bool = False
    scale: int = 1

    def parse(self, raw: Any) -> Any:
        if self.kind == "bool":
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            if text in ("1", "true", "yes", "on"):
                return True
            if text in ("0", "false", "no", "off"):
                return False
            raise SettingError(self.key, "must be on or off")
        if self.kind == "choice":
            text = str(raw).strip()
            for choice in self.choices:
                if text.lower() == choice.lower():
                    return choice
            names = [f'"{n}"' for n in (self.labels or self.choices)]
            raise SettingError(self.key, "must be one of " + ", ".join(names[:-1]) + " or " + names[-1])
        if self.kind == "text":
            text = " ".join(str(raw).split()) if raw is not None else ""
            if not text:
                raise SettingError(self.key, "must not be empty")
            if len(text) > self.max_len:
                raise SettingError(self.key, f"must be at most {self.max_len} characters")
            return text
        if isinstance(raw, bool):
            raise SettingError(self.key, "must be a number")
        try:
            if self.kind == "int":
                if isinstance(raw, float) and not raw.is_integer():
                    raise ValueError
                value: float = int(str(raw).strip()) if not isinstance(raw, int | float) else int(raw)
            else:
                value = float(str(raw).strip()) if not isinstance(raw, int | float) else float(raw)
                if not math.isfinite(value):
                    raise ValueError
        except ValueError:
            raise SettingError(
                self.key, "must be a whole number" if self.kind == "int" else "must be a number"
            ) from None
        assert self.lo is not None and self.hi is not None
        if value == 0 and self.zero_ok:
            return 0
        if not self.lo <= value <= self.hi:
            span = f"between {_number(self.lo)} and {_number(self.hi)}" + (
                f" {self.unit}" if self.unit else ""
            )
            raise SettingError(self.key, f"must be 0 (off) or {span}" if self.zero_ok else f"must be {span}")
        return value


def _number(value: float) -> str:
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,}"


STACK_LOCK_HOW = "so it can't be changed here. Change or remove it in your stack, then redeploy."


class SettingError(ValueError):
    def __init__(self, key: str, message: str):
        super().__init__(f"{key} {message}")
        self.key = key
        self.message = message


def _spec(key: str, kind: str, default: Any, group: str, owner: str, **more: Any) -> SettingSpec:
    if kind not in SETTING_KINDS:
        raise ValueError(kind)
    return SettingSpec(key=key, kind=kind, default=default, group=group, owner=owner, **more)


_MODES = ("manual", "semi", "auto")
_MODE_NAMES = tuple(MODE_LABELS[m] for m in _MODES)
_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

MANAGED_SETTINGS: dict[str, SettingSpec] = {
    s.key: s
    for s in (
        _spec(
            "approval_mode_default",
            "choice",
            "manual",
            "approvals",
            "A",
            choices=_MODES,
            labels=_MODE_NAMES,
        ),
        _spec(
            "approval_mode_max",
            "choice",
            "auto",
            "approvals",
            "A",
            choices=_MODES,
            labels=_MODE_NAMES,
        ),
        _spec("auto_apply_max_rows", "int", 5, "approvals", "A", lo=1, hi=100),
        _spec("auto_big_edit_rows", "int", 20, "approvals", "A", lo=1, hi=100),
        _spec("proposal_expiry_days", "int", 7, "approvals", "A", lo=1, hi=30),
        _spec("apply_in_chat", "bool", True, "approvals", "A", restart=True, env="MTG_APPLY_IN_CHAT"),
        _spec(
            "deck_sync_minutes",
            "int",
            30,
            "sync",
            "B",
            lo=30,
            hi=24 * 60,
            zero_ok=True,
            restart=True,
            env="MTG_DECK_SYNC_MINUTES",
        ),
        _spec("archidekt_backups", "bool", True, "backups", "B", env="MTG_ARCHIDEKT_BACKUPS"),
        _spec("archidekt_backup_folder", "text", "MTG Gateway Backups", "backups", "B", max_len=100),
        _spec("archidekt_backup_copies", "int", 10, "backups", "B", lo=1, hi=50),
        _spec(
            "archidekt_backup_box_default",
            "bool",
            False,
            "backups",
            "B",
        ),
        _spec("snapshots_per_deck", "int", 25, "backups", "B", lo=5, hi=100),
        _spec("backup_hour_utc", "int", 3, "backups", "B", lo=0, hi=23, restart=True),
        _spec("backup_keep_days", "int", 14, "backups", "B", lo=1, hi=3650, restart=True),
        _spec("forge_games", "int", 5, "simulation", "C", lo=1, hi=50),
        _spec("forge_parallel_games", "int", 4, "simulation", "C", lo=1, hi=16),
        _spec(
            "watchlists_enabled", "bool", True, "watchlists", "B", restart=True, env="MTG_WATCHLISTS_ENABLED"
        ),
        _spec("watch_max_cards", "int", 0, "watchlists", "B", lo=0, hi=1_000_000),
        _spec("watch_max_decks", "int", 100, "watchlists", "B", lo=0, hi=100),
        _spec(
            "price_history_days",
            "int",
            365,
            "watchlists",
            "B",
            lo=30,
            hi=3650,
            restart=True,
        ),
        _spec("price_hour_utc", "int", 6, "watchlists", "B", lo=0, hi=23, restart=True),
        _spec(
            "server_name",
            "text",
            "MTG Assistant Gateway",
            "general",
            "B",
            max_len=100,
            restart=True,
            env="MTG_SERVER_NAME",
        ),
        _spec("update_check", "bool", True, "general", "B", restart=True, env="MTG_UPDATE_CHECK"),
        _spec("printings_copy", "bool", True, "general", "B"),
        _spec("log_level", "choice", "INFO", "general", "B", choices=_LOG_LEVELS, restart=True),
        _spec(
            "browser_session_ttl",
            "int",
            7,
            "signin",
            "B",
            lo=1,
            hi=30,
            scale=86400,
            env="MTG_BROWSER_SESSION_TTL",
        ),
        _spec("browser_session_max_age", "int", 30, "signin", "B", lo=1, hi=365, scale=86400),
        _spec(
            "access_token_ttl", "int", 1, "signin", "B", lo=1, hi=24, scale=3600, env="MTG_ACCESS_TOKEN_TTL"
        ),
        _spec(
            "refresh_token_ttl",
            "int",
            30,
            "signin",
            "B",
            lo=1,
            hi=365,
            scale=86400,
            env="MTG_REFRESH_TOKEN_TTL",
        ),
        _spec(
            "archidekt_calls_per_10_min",
            "int",
            120,
            "pacing",
            "B",
            lo=10,
            hi=120,
            restart=True,
        ),
        _spec(
            "archidekt_min_interval",
            "float",
            1.0,
            "pacing",
            "B",
            lo=1.0,
            hi=10.0,
            restart=True,
        ),
        _spec(
            "archidekt_max_per_minute",
            "int",
            30,
            "pacing",
            "B",
            lo=1,
            hi=40,
            restart=True,
        ),
        _spec("archidekt_retries", "int", 2, "pacing", "B", lo=0, hi=2, restart=True),
        _spec(
            "archidekt_backoff_base",
            "float",
            1.0,
            "pacing",
            "B",
            lo=1.0,
            hi=10.0,
            restart=True,
        ),
        _spec(
            "archidekt_cache_seconds",
            "int",
            60,
            "pacing",
            "B",
            lo=60,
            hi=900,
            restart=True,
        ),
        _spec(
            "archidekt_card_cache_seconds",
            "int",
            3600,
            "pacing",
            "B",
            lo=3600,
            hi=86400,
            restart=True,
        ),
        _spec(
            "scryfall_lookup_interval",
            "float",
            0.5,
            "pacing",
            "B",
            lo=0.5,
            hi=5.0,
            restart=True,
        ),
        _spec(
            "scan_fuzzy_min_similarity",
            "float",
            0.65,
            "scan",
            "B",
            lo=0.3,
            hi=1.0,
            restart=True,
        ),
        _spec(
            "scan_fuzzy_confident_similarity",
            "float",
            0.8,
            "scan",
            "B",
            lo=0.3,
            hi=1.0,
            restart=True,
        ),
        _spec(
            "scan_ambiguity_margin",
            "float",
            0.05,
            "scan",
            "B",
            lo=0.0,
            hi=0.5,
            restart=True,
        ),
        _spec(
            "scan_auto_add_confidence",
            "float",
            80.0,
            "scan",
            "B",
            lo=0.0,
            hi=100.0,
            restart=True,
        ),
        _spec(
            "scan_foil_star_ink_ratio",
            "float",
            0.09,
            "scan",
            "B",
            lo=0.01,
            hi=0.9,
            restart=True,
        ),
        _spec(
            "scan_glare_ratio",
            "float",
            0.08,
            "scan",
            "B",
            lo=0.005,
            hi=0.9,
            restart=True,
        ),
        _spec(
            "scan_min_ocr_confidence",
            "float",
            50.0,
            "scan",
            "B",
            lo=0.0,
            hi=100.0,
            restart=True,
        ),
        _spec("scan_art_enabled", "bool", True, "scan", "B", restart=True, env="MTG_SCAN_ART_ENABLED"),
        _spec(
            "scan_art_max_distance",
            "int",
            380,
            "scan",
            "B",
            lo=0,
            hi=1024,
            restart=True,
        ),
        _spec(
            "scan_art_min_margin",
            "int",
            40,
            "scan",
            "B",
            lo=0,
            hi=1024,
            restart=True,
        ),
        _spec(
            "scan_art_max_printings",
            "int",
            250,
            "scan",
            "B",
            lo=1,
            hi=2000,
            restart=True,
        ),
        _spec(
            "scan_art_image_interval",
            "float",
            0.1,
            "scan",
            "B",
            lo=0.1,
            hi=5.0,
            restart=True,
        ),
        _spec(
            "scan_art_images_per_hour",
            "int",
            1500,
            "scan",
            "B",
            lo=1,
            hi=1500,
            restart=True,
        ),
        _spec(
            "scan_art_max_galleries",
            "int",
            500,
            "scan",
            "B",
            lo=1,
            hi=100000,
            restart=True,
        ),
        _spec(
            "scan_art_gallery_idle_days",
            "int",
            180,
            "scan",
            "B",
            lo=1,
            hi=3650,
            restart=True,
        ),
    )
}

_UNITS = {
    "deck_sync_minutes": "minutes",
    "proposal_expiry_days": "days",
    "backup_keep_days": "days",
    "price_history_days": "days",
    "scan_art_gallery_idle_days": "days",
    "browser_session_ttl": "days",
    "browser_session_max_age": "days",
    "access_token_ttl": "hours",
    "refresh_token_ttl": "days",
    "archidekt_min_interval": "seconds",
    "archidekt_backoff_base": "seconds",
    "archidekt_cache_seconds": "seconds",
    "archidekt_card_cache_seconds": "seconds",
    "scryfall_lookup_interval": "seconds",
    "scan_art_image_interval": "seconds",
}
MANAGED_SETTINGS = {k: replace(s, unit=_UNITS[k]) if k in _UNITS else s for k, s in MANAGED_SETTINGS.items()}


def _deployment_value(settings: Settings, spec: SettingSpec) -> Any:
    value = getattr(settings, spec.key)
    if spec.scale != 1:
        days = value / spec.scale
        return int(days) if float(days).is_integer() else round(days, 2)
    return value


def with_stored(settings: Settings, db: Any) -> Settings:
    stored = db.stored_settings()
    changes: dict[str, Any] = {}
    for key, raw in stored.items():
        spec = MANAGED_SETTINGS.get(key)
        if spec is None or key in settings.env_set:
            continue
        try:
            value = spec.parse(raw)
        except SettingError:
            logger.warning("stored setting %s is out of bounds; the default applies", key)
            continue
        changes[key] = value * spec.scale
    return replace(settings, **changes) if changes else settings


class LiveSettings:
    def __init__(self, settings: Settings, db: Any):
        self.settings = settings
        self.db = db
        self._lock = threading.Lock()
        self._stored: dict[str, Any] | None = None
        self.on_change: list[Callable[[str], None]] = []

    def _load(self) -> dict[str, Any]:
        with self._lock:
            if self._stored is None:
                self._stored = dict(self.db.stored_settings())
            return self._stored

    def reload(self) -> None:
        with self._lock:
            self._stored = None

    @staticmethod
    def spec(key: str) -> SettingSpec:
        try:
            return MANAGED_SETTINGS[key]
        except KeyError:
            raise SettingError(key, "isn't one of the Settings page's settings") from None

    def locked(self, key: str) -> bool:
        self.spec(key)
        return key in self.settings.env_set

    def source(self, key: str) -> str:
        if self.locked(key):
            return "deployment"
        return "dashboard" if key in self._load() and self._stored_value(key) is not None else "default"

    def _stored_value(self, key: str) -> Any:
        spec = self.spec(key)
        if key not in self._load():
            return None
        try:
            return spec.parse(self._load()[key])
        except SettingError:
            logger.warning("stored setting %s is out of bounds; the default applies", key)
            return None

    def seconds(self, key: str) -> int:
        spec = self.spec(key)
        if key in self.settings.env_set:
            return int(getattr(self.settings, key))
        return int(self.get(key) * spec.scale)

    def get(self, key: str) -> Any:
        spec = self.spec(key)
        if key in self.settings.env_set:
            return _deployment_value(self.settings, spec)
        stored = self._stored_value(key)
        return spec.default if stored is None else stored

    def set(self, key: str, raw: Any, *, by: str | None) -> Any:
        spec = self.spec(key)
        if self.locked(key):
            raise SettingError(key, f"is set in your stack as {spec.env}, {STACK_LOCK_HOW}")
        value = spec.parse(raw)
        previous = self.get(key)
        self.db.save_setting(key, value, by=by)
        with self._lock:
            if self._stored is not None:
                self._stored[key] = value
        self.db.audit("setting_changed", sub=by, detail={"key": key, "value": value, "previous": previous})
        self._changed(key)
        return value

    def reset(self, key: str, *, by: str | None) -> None:
        spec = self.spec(key)
        if self.locked(key):
            raise SettingError(key, f"is set in your stack as {spec.env}, {STACK_LOCK_HOW}")
        previous = self.get(key)
        cleared = self.db.clear_setting(key)
        with self._lock:
            if self._stored is not None:
                self._stored.pop(key, None)
        if cleared:
            self.db.audit(
                "setting_changed", sub=by, detail={"key": key, "value": spec.default, "previous": previous}
            )
            self._changed(key)

    def _changed(self, key: str) -> None:
        for hook in list(self.on_change):
            try:
                hook(key)
            except Exception:
                logger.exception("a setting change listener failed")

    def describe(self) -> list[dict[str, Any]]:
        changed = self.db.setting_changes()
        return [
            {
                "key": spec.key,
                "env": spec.env,
                "group": spec.group,
                "kind": spec.kind,
                "value": self.get(spec.key),
                "default": spec.default,
                "source": self.source(spec.key),
                "lo": spec.lo,
                "hi": spec.hi,
                "choices": list(spec.choices),
                "max_len": spec.max_len,
                "restart": spec.restart,
                **({"changed": changed[spec.key]} if spec.key in changed else {}),
            }
            for spec in MANAGED_SETTINGS.values()
        ]
