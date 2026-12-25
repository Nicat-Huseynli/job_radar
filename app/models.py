from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import UniqueConstraint
from sqlalchemy import ARRAY, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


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


class Cv(Base):
    """Yüklənmiş CV: bütöv mətn. Layihədə bir dəfə yüklənir, yenisi köhnəsini əvəz edir."""

    __tablename__ = "cvs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    text: Mapped[str] = mapped_column(Text)
    skills: Mapped[list[str] | None] = mapped_column(ARRAY(String))  # ilk balda çıxarılır
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CvChunk(Base):
    """CV-nin kiçik parçası və onun vektoru (RAG axtarışı üçün)."""

    __tablename__ = "cv_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cv_id: Mapped[int] = mapped_column(ForeignKey("cvs.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))


class Match(Base):
    """Vakansiyanın CV ilə uyğunluğu: bal və bacarıq siyahıları. Hər vakansiya üçün bir sətir."""

    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"), unique=True)
    cv_id: Mapped[int] = mapped_column(ForeignKey("cvs.id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(Integer)  # 0-100
    coverage: Mapped[float | None] = mapped_column(Float)
    similarity: Mapped[float] = mapped_column(Float)
    matched: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    missing: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InterviewPrep(Base):
    """Vakansiya üçün hazırlanmış müsahibə sualları (bir dəfə yaradılıb saxlanır)."""

    __tablename__ = "interview_preps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"), unique=True)
    questions: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Document(Base):
    """Vakansiya üçün hazırlanmış sənəd: uyğunlaşdırılmış CV ('cv') və ya motivasiya məktubu ('letter')."""

    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("vacancy_id", "kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(String(5))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Application(Base):
    """Vakansiyaya müraciət və onun statusu. Hər vakansiya üçün bir sətir."""

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # xatırlatma göndərilibsə
