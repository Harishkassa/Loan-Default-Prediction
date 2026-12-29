"""Read settings from .env (or the same environment variables) and create secrets in it.

In Docker the passwords come as files instead: DB_PASSWORD is in /run/secrets/db_password.
Which model is live is not in .env but in configs/live_model.txt, so Git keeps its history.
"""
import os
import re
import secrets
from pathlib import Path

from dotenv import dotenv_values

from loan_default.errors import ConfigError

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
SECRETS = Path("/run/secrets")
# The bundle the API uses, such as v1. Promotion and rollback change this file, and nothing else.
LIVE_MODEL_FILE = ENV_FILE.parent / "configs" / "live_model.txt"


def read_settings(*names: str, env_file: str | Path = ENV_FILE) -> dict[str, str]:
    """Return these settings. Environment variables win over the files; a blank one is an error."""
    files = {name: SECRETS / name.lower() for name in names}
    in_docker = {name: file.read_text("utf-8").strip() for name, file in files.items() if file.is_file()}
    values = {**dotenv_values(env_file), **in_docker, **os.environ}
    missing = [name for name in names if not values.get(name)]
    if missing:
        raise ConfigError(f"Not set in .env: {', '.join(missing)}")
    return {name: values[name] for name in names}


def is_on(name: str, env_file: str | Path = ENV_FILE) -> bool:
    """A yes/no setting. Off unless it is "on"."""
    value = os.environ.get(name) or dotenv_values(env_file).get(name) or ""
    return value.strip().lower() == "on"


def live_version(file: Path = LIVE_MODEL_FILE) -> str:
    text = file.read_text(encoding="utf-8").strip() if file.is_file() else ""
    if not re.fullmatch(r"v\d+", text):
        raise ConfigError(f"{file} must contain the version of the live model, such as v1")
    return text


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
