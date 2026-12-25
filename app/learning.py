"""Həftəlik öyrənmə planı: hər həftə çatmayan bir bacarıq.

Hansı bacarığın hansı həftəyə düşdüyünü kod seçir, tapşırıqları Gemini yazır.
"""
import os
from collections import defaultdict

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.links import make_links
from app.models import Match, Vacancy


class TaskDraft(BaseModel):
    text: str = Field(description="Bir konkret tapşırıq")
    doc_url: str = Field("", description="Rəsmi sənəd səhifəsi, əmin deyilsənsə boş")
    search_query: str = Field(description="Bu tapşırığı öyrənmək üçün axtarış sözləri")


class WeekDraft(BaseModel):
    skill: str = Field(description="Verilmiş siyahıdakı bacarıq, hərfi köçürülmüş")
    goal: str = Field(description="Həftənin sonunda nə edə biləcəyi, bir cümlə")
    tasks: list[TaskDraft] = Field(description="4 konkret tapşırıq, sadədən çətinə")
    project: TaskDraft = Field(description="CV-də göstərilə bilən kiçik praktik iş")
    check: str = Field(description="Özünü yoxlamaq üçün bir müsahibə sualı")


class PlanDraft(BaseModel):
    weeks: list[WeekDraft]


def pick_skills(db: Session, limit: int) -> list[dict]:
    """Ən faydalı çatmayan bacarıqlar.

    Hər vakansiya öz balı qədər səs verir: 80 ballıq vakansiyada çatmayan bacarıq
    30 ballıqdakından vacibdir, çünki o işə daha yaxınsan. Şübhəli vakansiyalar sayılmır.
    """
    rows = db.execute(
        select(Match.missing, Match.score)
        .join(Vacancy, Vacancy.id == Match.vacancy_id)
        .where(Vacancy.suspicion_level.is_distinct_from("şübhəli"))
    ).all()
    weight, count = defaultdict(int), defaultdict(int)
    for missing, score in rows:
        for skill in missing:
            weight[skill] += score
            count[skill] += 1
    best = sorted(weight, key=lambda s: (-weight[s], s))[:limit]
    return [{"skill": s, "vacancies": count[s]} for s in best]


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a mentor who writes a weekly learning plan for a job seeker. "
            "Write exactly one week for EACH skill in the list, in the same order, and copy "
            "the skill name exactly.\n"
            "Rules:\n"
            "- The whole week must fit into {hours} hours for a beginner in that skill. If the "
            "skill is large, teach only the basics that a junior needs.\n"
            "- tasks: exactly 4, each one concrete action with a visible result and its time in "
            "hours, e.g. 'Dockerfile yaz və FastAPI tətbiqini konteynerdə işə sal (2 saat)'. "
            "Together with the project they must not exceed {hours} hours.\n"
            "- project: a small piece of work that builds on skills the person already has.\n"
            "- doc_url: for each task and project, one page of the official documentation that "
            "explains it. Only if you are sure that the page exists, otherwise empty.\n"
            "- search_query: 3 to 7 English words that find a good tutorial for exactly this task.\n"
            "- Do not write links, course names or book names in the other fields. Do not promise a job.\n"
            "- Language: simple Azerbaijani, technical terms in English.",
        ),
        (
            "human",
            "Skills to learn, one per week:\n{skills}\n\nSkills the person already has: {known}",
        ),
    ]
)


def build_learning_chain(llm=None):
    if llm is None:
        llm = ChatGoogleGenerativeAI(
            model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
            temperature=0.4,
            timeout=90,
            max_retries=3,
        )
    return PROMPT | llm.with_structured_output(PlanDraft)


def make_weeks(chosen: list[dict], known: list[str], hours: int, chain) -> list[dict]:
    """Gemini-nin cavabını yoxlayıb bazaya yazılacaq formaya salır."""
    draft = chain.invoke(
        {
            "skills": "\n".join(f"{i}. {c['skill']}" for i, c in enumerate(chosen, 1)),
            "known": ", ".join(known) or "məlum deyil",
            "hours": hours,
        }
    )
    by_skill = {w.skill.strip().lower(): w for w in draft.weeks}
    weeks, drafts = [], []
    for c in chosen:
        week = by_skill.get(c["skill"].lower())
        if week is None or not week.tasks:
            raise ValueError(f"Gemini {c['skill']} üçün həftə yazmadı, yenidən cəhd et.")
        # Kiçik layihə də tapşırıqdır: onu da "etdim" kimi qeyd etmək olsun.
        project = week.project.model_copy(update={"text": f"Kiçik layihə: {week.project.text}"})
        steps = week.tasks + [project]
        drafts += steps
        weeks.append(
            {
                "skill": c["skill"],
                "vacancies": c["vacancies"],
                "goal": week.goal,
                "tasks": [{"text": t.text, "done": False} for t in steps],
                "check": week.check,
            }
        )
    # Bütün linklər birlikdə yoxlanır, sonra hər tapşırığa öz linkləri yazılır.
    links = make_links([(t.doc_url, t.search_query) for t in drafts])
    for task, found in zip((t for w in weeks for t in w["tasks"]), links):
        task["links"] = found
    return weeks
