from __future__ import annotations

from functools import lru_cache

from sqlalchemy import create_engine

from app.common.config import (
    MARIADB_DATABASE,
    MARIADB_HOST,
    MARIADB_PASSWORD,
    MARIADB_PORT,
    MARIADB_USER,
    DB_CONNECTION_STRING,
)
import logging


def _build_mariadb_url() -> str:
    if DB_CONNECTION_STRING:
        return DB_CONNECTION_STRING

    required = {
        "MARIADB_HOST": MARIADB_HOST,
        "MARIADB_PORT": MARIADB_PORT,
        "MARIADB_USER": MARIADB_USER,
        "MARIADB_PASSWORD": MARIADB_PASSWORD,
        "MARIADB_DATABASE": MARIADB_DATABASE,
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        joined = ", ".join(missing)
        raise RuntimeError(f"MariaDB configuration is incomplete: missing {joined}")

    return f"mysql+pymysql://{MARIADB_USER}:{MARIADB_PASSWORD}@{MARIADB_HOST}:{MARIADB_PORT}/{MARIADB_DATABASE}"


@lru_cache(maxsize=1)
def get_mariadb_engine():
    return create_engine(_build_mariadb_url(), pool_pre_ping=True)
