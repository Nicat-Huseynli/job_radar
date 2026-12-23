import os

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Cv, CvChunk, Match, Vacancy
from app.skills import normalize_skills


# ---------- Gemini-nin qaytaracağı formalar ----------
class CvProfile(BaseModel):
    skills: list[str] = Field(description="CV-də açıq yazılmış texniki bacarıqlar")


class SkillMatch(BaseModel):
    matched: list[str] = Field(description="CV-nin əhatə etdiyi vakansiya bacarıqları")
    missing: list[str] = Field(description="CV-də olmayan vakansiya bacarıqları")


CV_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Extract the technical skills (programming languages, frameworks, libraries, "
            "databases, tools, cloud, methods) that are EXPLICITLY written in this CV. "
            "Do not infer or add skills that are not written. Write each skill in its "
            "common English form (e.g. 'PostgreSQL', 'FastAPI'), without duplicates. "
            "Do not include soft skills or spoken languages.",
        ),
        ("human", "{cv_text}"),
    ]
)

MATCH_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You compare a CV with a vacancy. You get the CV skills and the skills the "
            "vacancy requires. Put each vacancy skill into 'matched' or 'missing'.\n"
            "Rules:\n"
            "- 'matched' means the CV skills clearly cover it: same technology, an alias "
            "(Postgres = PostgreSQL, sklearn = scikit-learn), or a more specific skill "
            "that includes it (PostgreSQL covers SQL).\n"
            "- A related but different technology does NOT match (Django is not FastAPI, "
            "Excel is not Power BI).\n"
            "- Copy every vacancy skill EXACTLY as given. Every vacancy skill must appear "
            "in exactly one list. Do not invent skills.",
        ),
        ("human", "CV skills: {cv_skills}\n\nVacancy required skills: {vacancy_skills}"),
    ]
)


def _llm():
    return ChatGoogleGenerativeAI(
        model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
        temperature=0,
        timeout=60,
        max_retries=3,
    )


def build_cv_chain(llm=None):
    return CV_PROMPT | (llm or _llm()).with_structured_output(CvProfile)


def build_match_chain(llm=None):
    return MATCH_PROMPT | (llm or _llm()).with_structured_output(SkillMatch)


# ---------- Bal düsturu ----------
SKILL_WEIGHT = 70  # bal: bacarıq əhatəsi (0-70)
SEMANTIC_WEIGHT = 30  # bal: CV ilə mənaca yaxınlıq (0-30)
# Cosine oxşarlığı bu aralıqda 0-dan 1-ə şkalalanır. Real nəticələrə baxıb dəyişmək olar.
SIM_LOW, SIM_HIGH = 0.4, 0.8


def compute_score(coverage: float | None, similarity: float) -> int:
    """Bal = 70 * bacarıq əhatəsi + 30 * mənaca yaxınlıq. Vakansiyada bacarıq yoxdursa, yalnız yaxınlıq."""
    semantic = min(max((similarity - SIM_LOW) / (SIM_HIGH - SIM_LOW), 0.0), 1.0)
    if coverage is None:
        return round(100 * semantic)
    return round(SKILL_WEIGHT * coverage + SEMANTIC_WEIGHT * semantic)


# ---------- Hesablama ----------
def get_cv_skills(db: Session, cv: Cv, chain) -> list[str]:
    """CV bacarıqlarını bir dəfə çıxarıb CV sətrində saxlayır."""
    if cv.skills is None:
        cv.skills = chain.invoke({"cv_text": cv.text}).skills
        db.commit()
    return cv.skills


def cv_similarity(db: Session, vacancy: Vacancy) -> float:
    """Vakansiyaya ən yaxın 3 CV parçasının orta cosine oxşarlığı (1 - məsafə)."""
    distance = CvChunk.embedding.cosine_distance(vacancy.embedding)
    distances = db.scalars(select(distance).order_by(distance).limit(3)).all()
    return sum(1 - d for d in distances) / len(distances) if distances else 0.0


def score_vacancy(db: Session, vacancy: Vacancy, cv: Cv, cv_skills: list[str], match_chain) -> Match:
    # Excel / Microsoft Excel kimi fərqli yazılışları vahid formaya salırıq.
    required = normalize_skills(vacancy.skills or [])
    vacancy.skills = required
    cv_skills = normalize_skills(cv_skills)
    if required:
        result = match_chain.invoke({"cv_skills": cv_skills, "vacancy_skills": required})
        matched_set = set(result.matched)
        # Gemini-nin cavabını vakansiya siyahısı ilə yoxlayırıq: yalnız real bacarıqlar qalır.
        matched = [s for s in required if s in matched_set]
        missing = [s for s in required if s not in matched_set]
        coverage = len(matched) / len(required)
    else:
        matched, missing, coverage = [], [], None

    similarity = cv_similarity(db, vacancy)
    match = Match(
        vacancy_id=vacancy.id,
        cv_id=cv.id,
        score=compute_score(coverage, similarity),
        coverage=coverage,
        similarity=round(similarity, 4),
        matched=matched,
        missing=missing,
    )
    db.execute(delete(Match).where(Match.vacancy_id == vacancy.id))
    db.add(match)
    db.commit()
    db.refresh(match)
    return match
