"""Parolu unudan istifadəçiyə yenisini qoyur. Terminalda işlət:

    docker compose exec api python -m app.reset_password istifadeci_adi
"""
import sys
from contextlib import suppress
from getpass import getpass

import redis
from sqlalchemy import delete, select

from app.auth import attempt_key, hasher
from app.cache import get_redis
from app.database import SessionLocal
from app.models import LoginSession, User
from app.schemas import RegisterIn


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("İstifadə: python -m app.reset_password istifadeci_adi")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == sys.argv[1].strip().lower()))
        if not user:
            sys.exit("Belə istifadəçi yoxdur.")
        password = getpass("Yeni parol (yazanda görünmür): ")
        if password != getpass("Təkrar yaz: "):
            sys.exit("Parollar eyni deyil.")
        try:
            RegisterIn(username=user.username, password=password)
        except ValueError:
            sys.exit("Parol zəifdir: ən azı 10 simvol olsun və istifadəçi adı ilə eyni olmasın.")
        user.password_hash = hasher.hash(password)
        db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
        db.commit()
        with suppress(redis.RedisError):  # səhv cəhdlərə görə bağlanıbsa, dərhal açılır
            get_redis().delete(attempt_key(user.username))
    print("Parol dəyişdi, bütün cihazlardakı girişlər bağlandı.")


if __name__ == "__main__":
    main()
