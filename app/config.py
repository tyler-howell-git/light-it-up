"""Settings, read from environment variables (and a local .env for development)."""

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
PLACEHOLDER_PREFIX = "YOUR_"


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


@dataclass(frozen=True)
class Settings:
    access_id: str
    access_secret: str
    endpoint: str
    db_path: Path
    allowed_hosts: list[str]

    @property
    def demo_mode(self) -> bool:
        """True until real credentials replace the placeholders."""
        return any(
            not v or v.startswith(PLACEHOLDER_PREFIX)
            for v in (self.access_id, self.access_secret)
        )


def load_settings() -> Settings:
    _load_dotenv(PROJECT_DIR / ".env")
    hosts = os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,*.ts.net")
    return Settings(
        access_id=os.environ.get("TUYA_ACCESS_ID", ""),
        access_secret=os.environ.get("TUYA_ACCESS_SECRET", ""),
        endpoint=os.environ.get("TUYA_ENDPOINT", "https://openapi.tuyaus.com").rstrip("/"),
        db_path=Path(os.environ.get("DB_PATH") or PROJECT_DIR / "data" / "geeni.db"),
        allowed_hosts=[h.strip() for h in hosts.split(",") if h.strip()],
    )
