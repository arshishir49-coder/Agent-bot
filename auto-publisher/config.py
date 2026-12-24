"""Configuration from environment variables (optionally loaded from .env)."""
import os
from dataclasses import dataclass
from pathlib import Path

BASE = Path(__file__).resolve().parent
ENV_FILE = BASE / ".env"


def load_env(path=ENV_FILE):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def require(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing {name}. Set it in .env or the environment.")
    return value


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    bot_token: str
    owner_id: int
    session: str
    data_dir: Path
    poll_seconds: int

    @classmethod
    def load(cls):
        load_env()
        try:
            return cls(
                api_id=int(require("API_ID")),
                api_hash=require("API_HASH"),
                bot_token=require("BOT_TOKEN"),
                owner_id=int(require("OWNER_ID")),
                session=require("TG_SESSION"),
                data_dir=Path(os.environ.get("DATA_DIR") or BASE / "data"),
                poll_seconds=max(15, int(os.environ.get("POLL_SECONDS") or 30)),
            )
        except ValueError:
            raise SystemExit("API_ID, OWNER_ID and POLL_SECONDS must be numbers.")
