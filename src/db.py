# src/db.py
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote_plus
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from dotenv import load_dotenv

# 1) 프로젝트 루트 .env 강제 로드
ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=True)

# 2) 환경변수 읽기 (.env 없으면 기본값 사용)
USER = os.getenv("MYSQL_USER", "root")
PWD  = quote_plus(os.getenv("MYSQL_PASSWORD", ""))  # 특수문자 대비
HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
PORT = int(os.getenv("MYSQL_PORT", "3306"))
DB   = os.getenv("MYSQL_DB", "stock_db")            # 기본값 stock_db로 교체

# 3) SQLAlchemy 접속 URL
DB_URL = f"mysql+pymysql://{USER}:{PWD}@{HOST}:{PORT}/{DB}?charset=utf8mb4"

def debug_print_dsn() -> None:
    """비밀번호 마스킹된 DSN 출력(디버그용)."""
    try:
        url = make_url(DB_URL)
        print("DB URL =", url.render_as_string(hide_password=True))
    except Exception:
        # 최소 Fallback
        print("DB URL =", DB_URL.split("@")[0] + "@***")

def create_engine_from_env(echo: bool = False, **kwargs):
    """환경변수(.env) 기반으로 새 엔진 생성."""
    return create_engine(DB_URL, pool_pre_ping=True, pool_recycle=3600, echo=echo, **kwargs)

def get_engine(echo: bool = False, **kwargs):
    """기존 코드 호환용 래퍼."""
    return create_engine_from_env(echo=echo, **kwargs)

# 일부 코드가 `from src.db import engine`로 쓸 수도 있어 준비
engine = create_engine_from_env(echo=False)

__all__ = ["DB_URL", "debug_print_dsn", "create_engine_from_env", "get_engine", "engine"]

if __name__ == "__main__":
    debug_print_dsn()
    with engine.connect() as conn:
        ver = conn.exec_driver_sql("SELECT VERSION()").scalar()
        who = conn.exec_driver_sql("SELECT CURRENT_USER()").scalar()
        dbn = conn.exec_driver_sql("SELECT DATABASE()").scalar()
        print(ver, who, dbn)