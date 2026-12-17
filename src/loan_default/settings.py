"""Read settings from .env (or the same environment variables) and create secrets in it."""
import os
import secrets
from pathlib import Path

from dotenv import dotenv_values

from loan_default.errors import ConfigError

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def read_settings(*names: str, env_file: str | Path = ENV_FILE) -> dict[str, str]:
    """Return these settings. Environment variables win over the file; a blank one is an error."""
    values = {**dotenv_values(env_file), **os.environ}
    missing = [name for name in names if not values.get(name)]
    if missing:
        raise ConfigError(f"Not set in .env: {', '.join(missing)}")
    return {name: values[name] for name in names}


def saved_or_new_secret(name: str, length: int = 32, env_file: str | Path = ENV_FILE) -> str:
    """Return the secret from .env, or make a random one and add it there."""
    saved = os.environ.get(name) or dotenv_values(env_file).get(name)
    if saved:
        return saved
    secret = secrets.token_urlsafe(length)
    path = Path(env_file)
    text = path.read_text(encoding="utf-8")
    ending = "" if not text or text.endswith("\n") else "\n"
    path.write_text(f"{text}{ending}{name}={secret}\n", encoding="utf-8")
    return secret
