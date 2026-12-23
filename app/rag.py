import os

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CvChunk, Vacancy

SYSTEM_PROMPT = """Sən iş axtaran şəxsə vakansiyalar barədə kömək edən köməkçisən.
Cavabı Azərbaycan dilində yaz, texniki terminləri ingiliscə saxla (Python, FastAPI və s.).

Qaydalar:
- Yalnız aşağıdakı "Vakansiyalar" və "CV parçaları" bölmələrindəki məlumata əsaslan.
- Cavab orada yoxdursa, "Bazada bu barədə məlumat yoxdur" de. Uydurma.
- Vakansiyadan danışanda onun adını və şirkətini (məlum olarsa) qeyd et.
- CV-də olmayan bacarığı şəxsdə varmış kimi yazma.
- Cavab qısa və aydın olsun."""

PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", SYSTEM_PROMPT),
        (
            "human",
            "Sual: {question}\n\nVakansiyalar:\n{vacancies}\n\nCV parçaları:\n{cv}",
        ),
    ]
)


def retrieve(db: Session, question_vec: list[float], k_vacancies: int = 4, k_cv: int = 3):
    """Sualın vektoruna ən yaxın vakansiyaları və CV parçalarını tapır (pgvector)."""
    vac_distance = Vacancy.embedding.cosine_distance(question_vec)
    vacancies = db.execute(
        select(Vacancy, vac_distance.label("distance"))
        .where(Vacancy.embedding.is_not(None))
        .order_by(vac_distance)
        .limit(k_vacancies)
    ).all()

    cv_distance = CvChunk.embedding.cosine_distance(question_vec)
    chunks = db.scalars(select(CvChunk).order_by(cv_distance).limit(k_cv)).all()
    return vacancies, chunks


def format_context(vacancies, chunks) -> tuple[str, str]:
    """Tapılanları Gemini-yə veriləcək mətn şəklinə salır."""
    vac_text = "\n\n".join(
        f"[Vakansiya #{v.id}] {v.title} | Şirkət: {v.company or 'məlum deyil'}\n"
        f"Bacarıqlar: {', '.join(v.skills)}\n{v.raw_text[:1500]}"
        for v, _ in vacancies
    )
    cv_text = "\n---\n".join(c.content for c in chunks) or "CV yüklənməyib."
    return vac_text or "Vakansiya yoxdur.", cv_text


def build_answer_chain(llm=None):
    if llm is None:
        llm = ChatGoogleGenerativeAI(
            model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
            temperature=0.2,
            timeout=60,
            max_retries=3,
        )
    return PROMPT | llm | StrOutputParser()
