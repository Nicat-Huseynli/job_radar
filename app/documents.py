import os
import re
from typing import Literal

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field


class DocResult(BaseModel):
    language: Literal["az", "en", "ru"] = Field(description="Vakansiya mətninin dili")
    content: str = Field(description="Hazır sənədin mətni")


COMMON_RULES = (
    "Write the document in the SAME language as the vacancy text (Azerbaijani 'az', English 'en' "
    "or Russian 'ru') and put that language code in 'language'.\n"
    "STRICT HONESTY RULES:\n"
    "- Use ONLY facts that are written in the CV. Never invent jobs, companies, projects, "
    "dates, numbers or skills.\n"
    "- Never claim a skill from the 'missing skills' list. The candidate does not have it.\n"
    "- You may translate, reorder and emphasize real experience that fits the vacancy.\n"
)

CV_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You rewrite a candidate's CV for one specific vacancy.\n" + COMMON_RULES +
            "- Output Markdown: a short professional summary, a Skills section, then Experience "
            "and Education exactly as in the CV. Put the skills the vacancy asks for (and the "
            "candidate really has) first.\n"
            "- Do not mention missing skills at all.",
        ),
        (
            "human",
            "Vacancy: {title} | {company}\nRequired skills: {skills}\n"
            "Skills the CV covers: {matched}\nMissing skills (never claim): {missing}\n\n"
            "Vacancy text:\n{vacancy_text}\n\nCV:\n{cv_text}",
        ),
    ]
)

LETTER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You write a short cover letter (motivation letter) for one specific vacancy.\n"
            + COMMON_RULES +
            "- 3 short paragraphs, 150-220 words, polite and concrete, no empty praise.\n"
            "- Connect 2-3 real CV facts to the vacancy needs.\n"
            "- You may say the candidate is eager to learn a missing skill, but never say they "
            "already have it.",
        ),
        (
            "human",
            "Vacancy: {title} | {company}\nRequired skills: {skills}\n"
            "Skills the CV covers: {matched}\nMissing skills (never claim): {missing}\n\n"
            "Vacancy text:\n{vacancy_text}\n\nCV:\n{cv_text}",
        ),
    ]
)


def _llm():
    return ChatGoogleGenerativeAI(
        model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
        temperature=0.3,
        timeout=90,
        max_retries=3,
    )


def build_cv_writer(llm=None):
    return CV_PROMPT | (llm or _llm()).with_structured_output(DocResult)


def build_letter_writer(llm=None):
    return LETTER_PROMPT | (llm or _llm()).with_structured_output(DocResult)


def find_claimed_missing(text: str, missing: list[str]) -> list[str]:
    """Mətndə adı keçən 'çatmayan' bacarıqları tapır (CV-yə olmayan bacarıq düşməməlidir)."""
    found = []
    for skill in missing:
        flags = 0 if len(skill) <= 3 else re.IGNORECASE  # 'Go', 'R' kimi qısa adlarda böyük/kiçik hərf vacibdir
        if re.search(rf"(?<![\w+#.]){re.escape(skill)}(?![\w+#])", text, flags):
            found.append(skill)
    return found
