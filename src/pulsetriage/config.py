"""Environment-driven configuration for PulseTriage AI."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: Path = Path("data/pulsetriage.db")
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    request_timeout_seconds: float = 30.0
    auto_refund_limit_usd: float = 50.0
    min_auto_confidence: float = 0.78
    webhook_url: str | None = None

    @property
    def mode(self) -> str:
        return "live-llm" if self.openai_api_key else "demo-local"

    @classmethod
    def from_env(cls, root: Path | None = None) -> "Settings":
        base = root or Path.cwd()
        env_file = base / ".env"
        if env_file.is_file():
            for raw in env_file.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

        db_raw = os.getenv("PULSETRIAGE_DB_PATH", "data/pulsetriage.db").strip()
        db_path = Path(db_raw)
        if not db_path.is_absolute():
            db_path = (base / db_path).resolve()

        return cls(
            host=os.getenv("PULSETRIAGE_HOST", "127.0.0.1").strip(),
            port=int(os.getenv("PULSETRIAGE_PORT", "8000")),
            db_path=db_path,
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip() or None,
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
            request_timeout_seconds=float(os.getenv("PULSETRIAGE_TIMEOUT_SECONDS", "30")),
            auto_refund_limit_usd=float(os.getenv("PULSETRIAGE_AUTO_REFUND_LIMIT_USD", "50.0")),
            min_auto_confidence=float(os.getenv("PULSETRIAGE_MIN_AUTO_CONFIDENCE", "0.78")),
            webhook_url=os.getenv("PULSETRIAGE_WEBHOOK_URL", "").strip() or None,
        )
