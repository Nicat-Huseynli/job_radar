from datetime import datetime

from pgvector.sqlalchemy import Vector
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
