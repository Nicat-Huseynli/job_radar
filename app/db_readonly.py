import os

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, text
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


# Şəxsi cədvəllərin özünə icazə yoxdur. Əvəzinə "me" sxemindəki eyniadlı görünüşlər (view) var:
# onlar yalnız app.user_id nömrəli istifadəçinin sətirlərini göstərir. Müraciətin qeydi (note) xaricdir.
OWN_VIEWS = {
    "matches": "id, vacancy_id, cv_id, score, coverage, similarity, matched, missing, created_at",
    "applications": "id, vacancy_id, status, applied_at, status_changed_at",
}


def create_own_views(raw, user: sql.Identifier) -> None:
    raw.execute("DROP SCHEMA IF EXISTS me CASCADE")
    raw.execute("CREATE SCHEMA me")
    for table, columns in OWN_VIEWS.items():
        # security_barrier: sorğudakı şərt başqasının sətrinə baxa bilməsin.
        raw.execute(
            f"CREATE VIEW me.{table} WITH (security_barrier) AS SELECT {columns} FROM public.{table} "
            "WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::int"
        )
    raw.execute(sql.SQL("GRANT USAGE ON SCHEMA me TO {}").format(user))
    raw.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA me TO {}").format(user))
    raw.execute(sql.SQL("ALTER ROLE {} SET search_path = me, public").format(user))
    # Gemini-nin yazdığı sorğu app.user_id-ni dəyişib başqasının adından oxuya bilməsin.
    raw.execute("REVOKE EXECUTE ON FUNCTION set_config(text, text, boolean) FROM PUBLIC")


def run_readonly(query: str, user_id: int) -> list[dict]:
    """Yoxlanmış SELECT-i oxu-yalnız istifadəçi ilə, yalnız user_id-nin məlumatı üzərində işlədir."""
    with readonly_engine.begin() as conn:
        conn.execute(text(f"SET LOCAL app.user_id = '{int(user_id)}'"))
        return [dict(row) for row in conn.execute(text(query)).mappings()]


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
        create_own_views(raw, user)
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
