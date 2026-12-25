from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Application, Vacancy

REMINDER_DAYS = 7
# Yalnız cavab gözlədiyimiz müraciətlər xatırladılır. Müsahibə və rəddə xatırlatma lazım deyil.
WAITING_STATUSES = ("göndərildi", "cavab gözlənilir")


def now() -> datetime:
    return datetime.now(timezone.utc)


def set_status(db: Session, vacancy_id: int, status: str, note: str | None) -> Application:
    """Müraciət yoxdursa yaradır, varsa statusunu yeniləyir."""
    app = db.scalar(select(Application).where(Application.vacancy_id == vacancy_id))
    if app is None:
        app = Application(
            vacancy_id=vacancy_id, status=status, applied_at=now(), status_changed_at=now()
        )
        db.add(app)
    elif app.status != status:
        app.status = status
        app.status_changed_at = now()  # 7 günlük sayğac yenidən başlayır
        app.reminded_at = None
    if note is not None:  # qeyd göndərilməyibsə, köhnəsi qalır
        app.note = note
    db.commit()
    return app


def list_applications(db: Session, status: str | None = None):
    query = select(Application, Vacancy).join(Vacancy, Vacancy.id == Application.vacancy_id)
    if status:
        query = query.where(Application.status == status)
    return db.execute(query.order_by(Application.status_changed_at.desc())).all()


def due_reminders(db: Session, days: int = REMINDER_DAYS):
    """Ən azı `days` gündür cavabsız qalan və hələ xatırladılmamış müraciətlər."""
    limit = now() - timedelta(days=days)
    return db.execute(
        select(Application, Vacancy)
        .join(Vacancy, Vacancy.id == Application.vacancy_id)
        .where(
            Application.status.in_(WAITING_STATUSES),
            Application.status_changed_at <= limit,
            Application.reminded_at.is_(None),
        )
        .order_by(Application.status_changed_at)
    ).all()
