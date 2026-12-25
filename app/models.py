from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import UniqueConstraint
from sqlalchemy import ARRAY, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.ownership import Owned


EXTRACT_VERSION = 2  # extractor.py yeni sahə oxuyanda bunu 1 artır
EMBED_DIM = 768  # embedding vektorunun uzunluğu (rəqəm sayı)


class Vacancy(Base):
    """Bazadakı 'vacancies' cədvəli: hər sətir bir vakansiyadır."""

    __tablename__ = "vacancies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    company: Mapped[str | None] = mapped_column(String(255))
    skills: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    salary_min: Mapped[int | None] = mapped_column(Integer)
    salary_max: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str | None] = mapped_column(String(10))
    is_remote: Mapped[bool | None] = mapped_column(Boolean)
    location: Mapped[str | None] = mapped_column(String(255))
    seniority: Mapped[str | None] = mapped_column(String(20))  # intern, junior, middle, senior, unknown
    experience_min: Mapped[int | None] = mapped_column(Integer)  # il
    experience_max: Mapped[int | None] = mapped_column(Integer)
    age_min: Mapped[int | None] = mapped_column(Integer)
    age_max: Mapped[int | None] = mapped_column(Integer)
    # Elan hansı versiya ilə oxunub. Köhnədirsə, /process-new yeni sahələri doldurur.
    extract_version: Mapped[int] = mapped_column(Integer, default=EXTRACT_VERSION, server_default="0")
    source_url: Mapped[str | None] = mapped_column(String(1000))
    raw_text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    # Şübhəli vakansiya yoxlaması. Boşdursa, hələ yoxlanmayıb.
    suspicion_level: Mapped[str | None] = mapped_column(String(20))
    suspicion_score: Mapped[int | None] = mapped_column(Integer)
    suspicion_signals: Mapped[list | None] = mapped_column(JSONB)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # Telegram-a göndərilibsə
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class User(Base):
    """Hesab. Parolun özü yox, yalnız Argon2 izi saxlanır."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(30), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False)  # ilk qeydiyyatdan keçən
    birth_year: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LoginSession(Base):
    """Açıq giriş. Brauzerdəki açarın özü yox, izi saxlanır: baza oğurlansa da, hesaba girmək olmur."""

    __tablename__ = "login_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Cv(Owned, Base):
    """Yüklənmiş CV: bütöv mətn. Hər istifadəçinin bir CV-si olur, yenisi köhnəsini əvəz edir."""

    __tablename__ = "cvs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    text: Mapped[str] = mapped_column(Text)
    skills: Mapped[list[str] | None] = mapped_column(ARRAY(String))  # ilk balda çıxarılır
    level: Mapped[str | None] = mapped_column(String(20))  # intern, junior, middle, senior (level.py)
    roles: Mapped[list | None] = mapped_column(JSONB)  # axtarılan vəzifələr (roles.py), ilk axtarışda tapılır
    found: Mapped[dict | None] = mapped_column(JSONB)  # son internet axtarışı: vaxtı və vakansiya nömrələri
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CvChunk(Owned, Base):
    """CV-nin kiçik parçası və onun vektoru (RAG axtarışı üçün)."""

    __tablename__ = "cv_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cv_id: Mapped[int] = mapped_column(ForeignKey("cvs.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))


class Match(Owned, Base):
    """Vakansiyanın CV ilə uyğunluğu: bal və bacarıq siyahıları. Hər istifadəçinin hər vakansiyası üçün bir sətir."""

    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("user_id", "vacancy_id", name="uq_matches_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    cv_id: Mapped[int] = mapped_column(ForeignKey("cvs.id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(Integer)  # 0-100
    coverage: Mapped[float | None] = mapped_column(Float)
    similarity: Mapped[float] = mapped_column(Float)
    matched: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    missing: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InterviewPrep(Owned, Base):
    """Vakansiya üçün hazırlanmış müsahibə sualları (bir dəfə yaradılıb saxlanır)."""

    __tablename__ = "interview_preps"
    __table_args__ = (UniqueConstraint("user_id", "vacancy_id", name="uq_interview_preps_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    questions: Mapped[list] = mapped_column(JSONB)
    asked: Mapped[list | None] = mapped_column(JSONB)  # əvvəl verilmiş sualların mətni, təkrar olmasın deyə
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Document(Owned, Base):
    """Vakansiya üçün hazırlanmış sənəd: uyğunlaşdırılmış CV ('cv') və ya motivasiya məktubu ('letter')."""

    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("user_id", "vacancy_id", "kind", name="uq_documents_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(String(5))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Application(Owned, Base):
    """Vakansiyaya müraciət və onun statusu. Hər istifadəçinin hər vakansiyası üçün bir sətir."""

    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("user_id", "vacancy_id", name="uq_applications_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # xatırlatma göndərilibsə


class LearningPlan(Owned, Base):
    """Həftəlik öyrənmə planı. Hər istifadəçinin bir planı olur, yenisi köhnəsini əvəz edir."""

    __tablename__ = "learning_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hours_per_week: Mapped[int] = mapped_column(Integer)
    weeks: Mapped[list] = mapped_column(JSONB)  # bacarıq, məqsəd, tapşırıqlar və "etdim" qeydləri
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CoachChat(Owned, Base):
    """Öyrənmə planındakı köməkçi ilə söhbət. Hər tapşırığın yoxlaması ayrıca söhbətdir."""

    __tablename__ = "coach_chats"
    __table_args__ = (UniqueConstraint("plan_id", "mode", "week", "task"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("learning_plans.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(20))  # quiz, planner, interview
    week: Mapped[int] = mapped_column(Integer)  # aid deyilsə, -1
    task: Mapped[int] = mapped_column(Integer)
    messages: Mapped[list] = mapped_column(JSONB, default=list)
    quiz: Mapped[dict | None] = mapped_column(JSONB)  # suallar, gözlənilən cavablar, nəticələr


class LearnedSkill(Owned, Base):
    """Plandan öyrənilib CV-yə əlavə olunan bacarıq. Yeni PDF yükləyəndə silinmir."""

    __tablename__ = "learned_skills"
    __table_args__ = (UniqueConstraint("user_id", "skill", name="uq_learned_skills_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    skill: Mapped[str] = mapped_column(String(255))
    line: Mapped[str] = mapped_column(Text)  # CV-yə yazılan, istifadəçinin təsdiqlədiyi cümlə
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SeenLink(Base):
    """Avtomatik yığımın baxdığı link. İkinci dəfə açılmasın deyə saxlanır."""

    __tablename__ = "seen_links"

    url: Mapped[str] = mapped_column(String(1000), primary_key=True)
    status: Mapped[str] = mapped_column(String(20))  # əlavə olundu, dublikat, vaxtı keçib, tələb yoxdur, açılmadı
    tries: Mapped[int] = mapped_column(Integer, default=0)
    # Eyni elan başqa saytda əvvəl tapılıbsa, bazadakı həmin vakansiya
    vacancy_id: Mapped[int | None] = mapped_column(ForeignKey("vacancies.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
