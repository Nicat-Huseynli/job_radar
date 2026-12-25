"""Telegram xəbərdarlıqları: hansı mesajların göndəriləcəyini və mətnini hazırlayır.

Mesajı bu kod göndərmir. n8n /alerts-dən siyahını götürür, Telegram-a göndərir,
sonra ack_path ünvanını çağırır ki, eyni mesaj təkrar getməsin.
"""
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.age import age_warning, get_birth_year
from app.level import get_level, level_warning
from app.applications import due_reminders, now
from app.models import Application, Match, Vacancy

ALERT_MIN_SCORE = 70
# Bu səviyyələr üçün mesaj getmir (CV-nin öz səviyyəsi istisnadır). Middle da lazım deyilsə: ("middle", "senior")
ALERT_SKIP_LEVELS = ("senior",)


def _head(vacancy: Vacancy) -> str:
    # escape: vakansiya adındakı <, >, & işarələri Telegram-ın HTML formatını pozmasın
    company = f" ({escape(vacancy.company)})" if vacancy.company else ""
    return f"<b>{escape(vacancy.title)}</b>{company}"


def _link(vacancy: Vacancy) -> list[str]:
    return [escape(vacancy.source_url)] if vacancy.source_url else []


def match_text(vacancy: Vacancy, match: Match, birth_year: int | None = None, level: str | None = None) -> str:
    lines = [f"🎯 Yeni uyğun vakansiya: {match.score}/100", _head(vacancy)]
    if match.matched:
        lines.append("✅ Bilirsən: " + escape(", ".join(match.matched[:8])))
    if match.missing:
        lines.append("📚 Çatmır: " + escape(", ".join(match.missing[:8])))
    if vacancy.suspicion_level in ("diqqət", "şübhəli"):
        lines.append(f"⚠️ Yoxlama nəticəsi: {vacancy.suspicion_level}")
    for warning in (level_warning(vacancy, level), age_warning(vacancy, birth_year)):
        if warning:
            lines.append(f"⚠️ {warning}")
    return "\n".join(lines + _link(vacancy))


def reminder_text(vacancy: Vacancy, application: Application) -> str:
    days = (now() - application.status_changed_at).days
    lines = [
        f"⏰ {days} gündür cavab yoxdur",
        _head(vacancy),
        f"Status: {application.status}. Şirkətə yazıb soruşmağın vaxtıdır.",
    ]
    return "\n".join(lines + _link(vacancy))


def pending_alerts(db: Session, min_score: int = ALERT_MIN_SCORE) -> list[dict]:
    """Hələ göndərilməmiş xəbərdarlıqlar: yüksək ballı vakansiyalar və 7 günlük xatırlatmalar."""
    level = get_level(db)
    skipped = [name for name in ALERT_SKIP_LEVELS if name != level]
    matches = db.execute(
        select(Vacancy, Match)
        .join(Match, Match.vacancy_id == Vacancy.id)
        .where(
            Match.score >= min_score,
            Vacancy.notified_at.is_(None),
            # Səviyyəsi hələ təyin olunmayan (NULL) vakansiya da gözləyir, növbəti saat gələcək.
            Vacancy.seniority.not_in(skipped),
        )
        .order_by(Match.score.desc())
    ).all()
    birth_year = get_birth_year(db)
    alerts = [
        {"kind": "match", "text": match_text(v, m, birth_year, level), "ack_path": f"/vacancies/{v.id}/notified"}
        for v, m in matches
    ]
    alerts += [
        {"kind": "reminder", "text": reminder_text(v, a), "ack_path": f"/applications/{a.id}/reminded"}
        for a, v in due_reminders(db)
    ]
    return alerts
