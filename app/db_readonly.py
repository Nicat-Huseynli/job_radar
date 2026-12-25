import os

import psycopg
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.database import engine

RO_USER = os.environ.get("READONLY_DB_USER", "radar_ro")
RO_PASSWORD = os.environ.get("READONLY_DB_PASSWORD")
DB_NAME = os.environ["POSTGRES_DB"]

# Router-in SQL yolu yalnız bu cədvəl və sütunları görə bilər.
# Vakansiyanın bütöv mətni (raw_text) və vektorlar (embedding) buraya daxil deyil.
VACANCY_COLUMNS = [
    "id", "title", "company", "skills", "salary_min", "salary_max",
    "currency", "is_remote", "location", "seniority", "experience_min", "experience_max",
    "age_min", "age_max", "source_url", "created_at",
    "suspicion_level", "suspicion_score",
]


def ensure_readonly_role() -> bool:
    """Yalnız oxuya bilən baza istifadəçisi yaradır və ona yalnız lazım olan icazələri verir."""
    if not RO_PASSWORD:
        return False
    user = sql.Identifier(RO_USER)
    with engine.begin() as conn:
        raw = conn.connection.driver_connection  # psycopg bağlantısı
        exists = raw.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (RO_USER,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        raw.execute(
            sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                sql.SQL(verb), user, sql.Literal(RO_PASSWORD)
            )
        )
        # Bu istifadəçi heç nə yaza bilməz, sorğu 5 saniyədən uzun çəkə bilməz.
        raw.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '5s'").format(user))
        raw.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(user))
        raw.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(DB_NAME), user)
        )
        raw.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(user))
        # İcazələri sıfırlayıb yenidən veririk ki, köhnə icazə qalmasın.
        raw.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(user))
        raw.execute(
            sql.SQL("GRANT SELECT ({}) ON vacancies TO {}").format(
                sql.SQL(", ").join(sql.Identifier(c) for c in VACANCY_COLUMNS), user
            )
        )
        raw.execute(sql.SQL("GRANT SELECT ON matches TO {}").format(user))
        # Müraciətlər: şəxsi qeydlər (note) xaric.
        raw.execute(
            sql.SQL(
                "GRANT SELECT (id, vacancy_id, status, applied_at, status_changed_at) "
                "ON applications TO {}"
            ).format(user)
        )
    return True


def make_readonly_engine() -> Engine | None:
    if not RO_PASSWORD:
        return None
    url = (
        f"postgresql+psycopg://{RO_USER}:{RO_PASSWORD}"
        f"@{os.environ.get('POSTGRES_HOST', 'db')}:{os.environ.get('POSTGRES_PORT', '5432')}"
        f"/{DB_NAME}"
    )
    return create_engine(url, pool_pre_ping=True)


readonly_engine = make_readonly_engine()
