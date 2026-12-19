"""Domain models for registered databases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class RegisteredDatabase:
    id: str
    user_id: UUID
    display_name: str
    host: str
    port: int
    dbname: str
    username: str
    password_enc: str
    sslmode: str
    created_at: datetime

    def dsn(self, password: str) -> str:
        """Build a PostgreSQL URI. Password must already be decrypted."""
        from urllib.parse import quote_plus

        user = quote_plus(self.username)
        pw = quote_plus(password)
        return (
            f"postgresql://{user}:{pw}@{self.host}:{self.port}/{self.dbname}?sslmode={self.sslmode}"
        )
