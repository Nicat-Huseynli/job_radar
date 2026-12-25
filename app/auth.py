"""Qeydiyyat, giriş və çıxış.

Parol heç yerdə açıq saxlanmır və loga yazılmır: bazada yalnız Argon2 izi (hash) olur, ondan parolu
geri almaq olmur. Girişdən sonra brauzerə təsadüfi açar verilir (HttpOnly cookie: JavaScript onu oxuya
bilmir), bazada isə həmin açarın yalnız izi saxlanır.
"""
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import redis
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.cache import get_redis
from app.database import get_db
from app.models import LoginSession, User
from app.ownership import claim_old_rows
from app.schemas import LoginIn, PasswordChangeIn, PasswordIn, RegisterIn, UserOut

COOKIE = "radar_session"
SESSION_DAYS = 14
MAX_ATTEMPTS = 5  # bir ad üçün 15 dəqiqədə ən çoxu neçə səhv parol
LOCK_SECONDS = 15 * 60

# HTTPS ilə işləyəndə .env-də COOKIE_SECURE=1 yaz: cookie şifrəsiz bağlantı ilə göndərilməyəcək.
COOKIE_SECURE = os.environ.get("COOKIE_SECURE") == "1"
REGISTRATION_OPEN = os.environ.get("REGISTRATION_OPEN", "1") == "1"
N8N_TOKEN = os.environ.get("N8N_TOKEN", "")

# Girişsiz açılan ünvanlar. Siyahıda olmayan hər endpoint, yeni yazılan da, giriş tələb edir.
PUBLIC_PATHS = {"/", "/health", "/auth/login", "/auth/register"}
# n8n X-Radar-Token açarı ilə yalnız bunları çağıra bilər, layihə sahibinin adından.
N8N_PATHS = {
    "/collect", "/process-new", "/alerts",
    "/vacancies/{vacancy_id}/notified", "/applications/{application_id}/reminded",
}
# Hamıya təsir edən və ya çox Gemini çağıran əməliyyatlar yalnız layihə sahibi üçündür.
OWNER_PATHS = {
    ("POST", "/collect"), ("GET", "/alerts"), ("POST", "/vacancies/{vacancy_id}/notified"),
    ("POST", "/check-all"), ("POST", "/vacancies/embed-missing"), ("POST", "/vacancies"),
}

hasher = PasswordHasher()
# Belə ad yoxdursa da, eyni qədər vaxt gedir ki, cavabın sürətindən adın olub-olmadığı bilinməsin.
DUMMY_HASH = hasher.hash(secrets.token_urlsafe())

router = APIRouter(prefix="/auth", tags=["auth"])


def now() -> datetime:
    return datetime.now(timezone.utc)


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_ok(password_hash: str, password: str) -> bool:
    try:
        return hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


# ---------- Hər sorğuda giriş yoxlaması ----------
def session_user(db: Session, request: Request) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return db.scalar(
        select(User)
        .join(LoginSession, LoginSession.user_id == User.id)
        .where(LoginSession.token_hash == fingerprint(token), LoginSession.expires_at > now())
    )


def n8n_user(db: Session, request: Request, path: str) -> User | None:
    token = request.headers.get("x-radar-token", "")
    if len(N8N_TOKEN) < 20 or path not in N8N_PATHS:
        return None
    if not secrets.compare_digest(token.encode(), N8N_TOKEN.encode()):
        return None
    return db.scalar(select(User).where(User.is_owner))


def require_login(request: Request, db: Session = Depends(get_db)) -> None:
    """Bütün endpoint-lərdən əvvəl işləyir və sessiyaya istifadəçinin nömrəsini yazır."""
    path = request.scope["route"].path
    if path in PUBLIC_PATHS:
        return
    user = session_user(db, request)
    request.state.by_n8n = False
    if user is None:
        user = n8n_user(db, request, path)
        request.state.by_n8n = user is not None
    if user is None:
        raise HTTPException(status_code=401, detail="Əvvəl hesabına daxil ol.")
    if (request.method, path) in OWNER_PATHS and not user.is_owner:
        raise HTTPException(status_code=403, detail="Bunu yalnız layihə sahibi edə bilər.")
    request.state.user = user
    db.info["user_id"] = user.id


# ---------- Səhv parolların sayı ----------
def attempt_key(username: str) -> str:
    return f"login:{fingerprint(username)}"


def count_attempt(username: str) -> str:
    """Cəhdi sayır. Say Redis-dədir və 15 dəqiqədən sonra özü silinir."""
    key = attempt_key(username)
    try:
        get_redis().set(key, 0, ex=LOCK_SECONDS, nx=True)
        attempts = get_redis().incr(key)
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="Giriş müvəqqəti işləmir, bir az sonra yoxla.")
    if attempts > MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Çox səhv cəhd oldu. 15 dəqiqə sonra yenidən yoxla.")
    return key


def check_password(user: User | None, username: str, password: str) -> bool:
    key = count_attempt(username)
    if not password_ok(user.password_hash if user else DUMMY_HASH, password) or user is None:
        return False
    get_redis().delete(key)
    return True


# ---------- Endpoint-lər ----------
def start_session(db: Session, response: Response, user: User) -> None:
    token = secrets.token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now()))
    db.add(LoginSession(token_hash=fingerprint(token), user_id=user.id, expires_at=now() + timedelta(days=SESSION_DAYS)))
    db.commit()
    response.set_cookie(
        COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict", secure=COOKIE_SECURE
    )


@router.post("/register", response_model=UserOut)
def register(req: RegisterIn, response: Response, db: Session = Depends(get_db)):
    """Yeni hesab açır. İlk hesab layihə sahibinindir və əvvəl yığılmış məlumatı alır."""
    if not REGISTRATION_OPEN:
        raise HTTPException(status_code=403, detail="Yeni qeydiyyat bağlıdır.")
    db.execute(text("SELECT pg_advisory_xact_lock(731)"))  # iki nəfər eyni anda "ilk" olmasın
    if db.scalar(select(User.id).where(User.username == req.username)):
        raise HTTPException(status_code=409, detail="Bu ad tutulub, başqasını seç.")
    first = db.scalar(select(func.count()).select_from(User)) == 0
    user = User(username=req.username, password_hash=hasher.hash(req.password.get_secret_value()), is_owner=first)
    db.add(user)
    db.flush()  # user.id almaq üçün
    if first:
        claim_old_rows(db, user.id)
    start_session(db, response, user)
    return user


@router.post("/login", response_model=UserOut)
def login(req: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == req.username))
    if not check_password(user, req.username, req.password.get_secret_value()):
        raise HTTPException(status_code=401, detail="Ad və ya parol səhvdir.")
    start_session(db, response, user)
    return user


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    db.execute(delete(LoginSession).where(LoginSession.token_hash == fingerprint(request.cookies.get(COOKIE, ""))))
    db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(request: Request):
    return request.state.user


@router.put("/password")
def change_password(req: PasswordChangeIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Parolu dəyişir və bütün cihazlardakı girişləri bağlayır, bu cihazda yenisini açır."""
    user = request.state.user
    if not check_password(user, user.username, req.current.get_secret_value()):
        raise HTTPException(status_code=403, detail="Hazırkı parol səhvdir.")
    user.password_hash = hasher.hash(req.new.get_secret_value())
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    start_session(db, response, user)
    return {"ok": True}


@router.delete("/me")
def delete_account(req: PasswordIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Hesabı, CV-ni və ona aid hər şeyi silir."""
    user = request.state.user
    if user.is_owner:
        raise HTTPException(status_code=409, detail="Layihə sahibinin hesabı silinmir: n8n və Telegram onunla işləyir.")
    if not check_password(user, user.username, req.password.get_secret_value()):
        raise HTTPException(status_code=403, detail="Parol səhvdir.")
    db.execute(delete(User).where(User.id == user.id))  # qalan cədvəllər ON DELETE CASCADE ilə silinir
    db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}
