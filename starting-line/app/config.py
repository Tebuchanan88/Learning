"""Configuration, read from the environment once per app instance."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MODEL = "claude-opus-5-6"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # per file, and per pasted text
MAX_REQUEST_BYTES = 200 * 1024 * 1024  # one upload request, several files
MAX_TEXT_CHARS = 4_000_000  # the text of one source after it is extracted (about 330 parts)
MAX_PASTE_BYTES = MAX_TEXT_CHARS * 4 + 64 * 1024  # the JSON body of a pasted source
MAX_JSON_BYTES = 2 * 1024 * 1024  # any other JSON body
MAX_LOGIN_BYTES = 16 * 1024
LONG_SOURCE_PARTS = 20  # reading more parts than this in one go needs a yes from the PM
SESSION_DAYS = 30


@dataclass(frozen=True)
class Config:
    data_dir: Path
    app_password: str  # "" means: loopback clients only
    secret_key: bytes
    env_model: str  # "" when STARTING_LINE_MODEL is unset
    fake_llm: bool
    cookie_secure: bool | None  # None: decide from the request
    local_only: bool = False  # with no password: answer this machine. Must be asked for (STARTING_LINE_LOCAL_ONLY=1)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "starting-line.db"


def _secret(data_dir: Path) -> bytes:
    """SECRET_KEY from the environment, else one generated once and kept in DATA_DIR."""
    env = os.environ.get("SECRET_KEY", "").strip()
    if env:
        return env.encode()
    path = data_dir / "secret_key"
    if path.exists():
        key = path.read_text().strip()
        if key:
            return key.encode()
    key = secrets.token_urlsafe(48)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:  # never readable by others, even briefly
        f.write(key)
    return key.encode()


def load_config() -> Config:
    data_dir = Path(os.environ.get("DATA_DIR", "./data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    secure = os.environ.get("COOKIE_SECURE", "").strip().lower()
    return Config(
        data_dir=data_dir,
        app_password=os.environ.get("APP_PASSWORD", ""),
        secret_key=_secret(data_dir),
        env_model=os.environ.get("STARTING_LINE_MODEL", "").strip(),
        fake_llm=os.environ.get("STARTING_LINE_FAKE_LLM", "") == "1",
        cookie_secure={"1": True, "true": True, "0": False, "false": False}.get(secure),
        local_only=os.environ.get("STARTING_LINE_LOCAL_ONLY", "").strip().lower() in ("1", "true"),
    )
