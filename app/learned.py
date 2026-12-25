"""Plandan öyrənilən bacarıqları CV-yə əlavə edir.

Yüklədiyin PDF və onun mətni dəyişmir. Öyrənilənlər ayrıca cədvəldə qalır və hər yerdə CV-nin
yanında istifadə olunur: balda, sənədlərdə, müsahibədə. Yeni CV yükləsən də silinmir.
"""
import os

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.documents import find_claimed_missing
from app.models import Cv, CvChunk, Document, LearnedSkill, Match, Vacancy
from app.skills import normalize_skills


class CvLine(BaseModel):
    line: str = Field(description="CV üçün bir-iki cümlə")


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Write one CV entry (1-2 sentences, at most 45 words) about a skill the person has just "
            "learned from a learning plan.\n"
            "- Use ONLY the finished tasks. Name concrete things that were done.\n"
            "- Say that it was a personal learning project. Never mention a job, a company, years, "
            "numbers that are not in the tasks, or words like 'expert' or 'advanced'.\n"
            "- Do not copy the hours from the tasks.\n"
            "- Plain text, no Markdown. Write in the same language as the CV and keep the skill name "
            "exactly as given.",
        ),
        ("human", "Skill: {skill}\nFinished tasks:\n{tasks}\n\nBeginning of the CV:\n{cv}"),
    ]
)


def build_cv_line_chain(llm=None):
    if llm is None:
        llm = ChatGoogleGenerativeAI(
            model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
            temperature=0.2,
            timeout=60,
            max_retries=3,
        )
    return PROMPT | llm.with_structured_output(CvLine)


def with_skill_name(line: str, skill: str) -> str:
    """Cümlədə bacarığın adı yoxdursa, əvvələ yazır."""
    line = " ".join(line.split())
    return line if find_claimed_missing(line, [skill]) else f"{skill}: {line}"


def write_line(week: dict, cv_text: str, chain) -> str:
    tasks = "\n".join(f"- {t['text']}" for t in week["tasks"] if t["done"])
    result = chain.invoke({"skill": week["skill"], "tasks": tasks, "cv": cv_text[:1500]})
    return with_skill_name(result.line, week["skill"])


def learned_rows(db: Session) -> list[LearnedSkill]:
    return list(db.scalars(select(LearnedSkill).order_by(LearnedSkill.id)))


def known_skills(db: Session, cv_skills: list[str] | None) -> list[str]:
    """CV-dəki və sonradan öyrənilən bacarıqlar birlikdə."""
    return normalize_skills((cv_skills or []) + [row.skill for row in learned_rows(db)])


def cv_text_for(db: Session, cv: Cv, limit: int) -> str:
    """CV mətni və ondan əvvəl öyrənilənlər: mətn kəsiləndə yeni bacarıq itməsin."""
    # Yeni PDF-də bu bacarıq artıq yazılıbsa, təkrarlamırıq.
    lines = [f"- {r.line}" for r in learned_rows(db) if not find_claimed_missing(cv.text, [r.skill])]
    head = "Recently learned (personal projects):\n" + "\n".join(lines) + "\n\n" if lines else ""
    return head + cv.text[:limit]


def add_chunk(db: Session, cv: Cv, row: LearnedSkill) -> None:
    """Öyrəniləni CV parçalarına qoşur ki, RAG və mənaca yaxınlıq da onu görsün."""
    db.add(CvChunk(cv_id=cv.id, position=-row.id, content=row.line, embedding=row.embedding))


def remove_chunk(db: Session, row: LearnedSkill) -> None:
    db.execute(delete(CvChunk).where(CvChunk.position == -row.id))


def reset_scores(db: Session, condition) -> list[dict]:
    """Bu bacarığı istəyən vakansiyaların köhnə balını silir, yenisini /process-new hesablayır."""
    rows = db.execute(
        select(Match, Vacancy.title).join(Vacancy, Vacancy.id == Match.vacancy_id).where(condition)
    ).all()
    changed = [{"vacancy_id": m.vacancy_id, "title": title, "old_score": m.score} for m, title in rows]
    ids = [c["vacancy_id"] for c in changed]
    db.execute(delete(Document).where(Document.vacancy_id.in_(ids)))  # köhnə CV ilə yazılıb
    db.execute(delete(Match).where(Match.vacancy_id.in_(ids)))
    return changed
