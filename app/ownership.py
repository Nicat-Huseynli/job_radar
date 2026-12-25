"""Hər istifadəçi yalnız öz məlumatını görsün.

Şəxsi cədvəllər (CV, bal, plan, müraciət...) Owned sinfindən yaranır və user_id sütunu alır.
Aşağıdakı iki qayda hər sorğuda özü işləyir: oxuyanda və siləndə yalnız öz sətirlərin seçilir,
yazanda sətrə sənin nömrən qoyulur. Ona görə endpoint-də filtri unutmaq məlumatı sızdırmır.

Diqqət: bu qayda text("SELECT ...") ilə yazılan xam SQL-ə aid deyil. Şəxsi cədvəli xam SQL ilə oxuma.
"""
from sqlalchemy import Connection, ForeignKey, event, text
from sqlalchemy.orm import Mapped, Session, mapped_column, with_loader_criteria


class Owned:
    """Şəxsi cədvəl: hər sətir bir istifadəçiyə aiddir."""

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


@event.listens_for(Session, "do_orm_execute")
def only_own_rows(state) -> None:
    if not state.is_orm_statement or state.is_column_load:
        return
    user_id = state.session.info.get("user_id", 0)  # giriş yoxdursa, 0: heç bir sətir tapılmır
    state.statement = state.statement.options(
        with_loader_criteria(Owned, lambda cls: cls.user_id == user_id, include_aliases=True)
    )


@event.listens_for(Session, "before_flush")
def stamp_owner(session: Session, *_) -> None:
    for row in session.new:
        if isinstance(row, Owned):
            row.user_id = session.info["user_id"]  # giriş yoxdursa, xəta verir və heç nə yazılmır


# Login-dən əvvəlki bazada bu cədvəllərdə vakansiya üzrə bir sətir olurdu, indi hər istifadəçi üçün bir sətirdir.
UNIQUE_PER_USER = {
    "matches": ("matches_vacancy_id_key", "vacancy_id"),
    "interview_preps": ("interview_preps_vacancy_id_key", "vacancy_id"),
    "applications": ("applications_vacancy_id_key", "vacancy_id"),
    "documents": ("documents_vacancy_id_kind_key", "vacancy_id, kind"),
    "learned_skills": ("learned_skills_skill_key", "skill"),
}


def add_user_columns(conn: Connection) -> None:
    """Köhnə bazaya user_id sütunlarını əlavə edir. Köhnə sətirlər ilk qeydiyyata qədər sahibsiz qalır."""
    for cls in Owned.__subclasses__():
        table = cls.__tablename__
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id integer REFERENCES users(id) ON DELETE CASCADE"))
        conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_user_id ON {table} (user_id)"))
    for table, (old_rule, columns) in UNIQUE_PER_USER.items():
        conn.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {old_rule}"))
        conn.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{table}_user ON {table} (user_id, {columns})"))


def claim_old_rows(session: Session, user_id: int) -> None:
    """Login-dən əvvəl yığılmış CV, bal, plan və müraciətləri ilk istifadəçiyə verir."""
    for cls in Owned.__subclasses__():
        session.execute(text(f"UPDATE {cls.__tablename__} SET user_id = :id WHERE user_id IS NULL"), {"id": user_id})
    if session.scalar(text("SELECT to_regclass('public.profile')")):  # doğum ili əvvəl ayrıca cədvəldə idi
        session.execute(
            text("UPDATE users SET birth_year = (SELECT birth_year FROM profile WHERE id = 1) WHERE id = :id"),
            {"id": user_id},
        )
