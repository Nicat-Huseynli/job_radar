import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# Bütün dəyərlər .env faylından gəlir (docker-compose env_file ilə ötürür).
DATABASE_URL = (
    f"postgresql+psycopg://{os.environ['POSTGRES_USER']}:{os.environ['POSTGRES_PASSWORD']}"
    f"@{os.environ.get('POSTGRES_HOST', 'db')}:{os.environ.get('POSTGRES_PORT', '5432')}"
    f"/{os.environ['POSTGRES_DB']}"
)

# pool_pre_ping: hər sorğudan əvvəl bağlantının canlı olduğunu yoxlayır (baza yenidən başlayanda xəta verməsin).
# hide_parameters: xəta loguna CV mətni və parol izi kimi dəyərlər düşməsin.
engine = create_engine(DATABASE_URL, pool_pre_ping=True, hide_parameters=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """Hər sorğu üçün bir baza sessiyası açır və sonda bağlayır."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
