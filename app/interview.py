import os

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

# Müsahibə hazırlığı yalnız bal bu həddən yüksək olanda açılır (layihə qeydlərində: 70).
INTERVIEW_MIN_SCORE = 70
# Gemini-yə "bunları təkrarlama" kimi göndərilən son sualların sayı (5 dəfəlik sual).
ASKED_LIMIT = 40


class InterviewQuestion(BaseModel):
    kind: str = Field(description="'technical', 'gap' və ya 'behavioral'")
    skill: str | None = Field(None, description="Sualın aid olduğu vakansiya bacarığı")
    question: str = Field(description="Müsahibə sualı")
    sample_answer: str = Field(description="Nümunə cavab, birinci şəxsdə")


class InterviewPrep(BaseModel):
    questions: list[InterviewQuestion]


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You prepare a candidate for a job interview. Write exactly 8 questions an "
            "interviewer is likely to ask for THIS vacancy:\n"
            "- 5 questions with kind='technical', about the vacancy's required skills. "
            "Prefer skills the CV covers ('matched'); set 'skill' to that vacancy skill.\n"
            "- 2 questions with kind='gap', about required skills the CV lacks ('missing'). "
            "The sample answer must be honest: admit the gap and explain how the candidate "
            "would learn it quickly. Never pretend the candidate knows it.\n"
            "- 1 question with kind='behavioral'.\n\n"
            "Language: write questions and answers in Azerbaijani, keep technical terms in "
            "English (Python, FastAPI, Docker...).\n"
            "Sample answers: first person, 3-5 sentences, concrete. Use ONLY experience "
            "that is written in the CV excerpt. Do not invent projects, companies, years "
            "or numbers.\n\n"
            "Do not repeat or rephrase any of the already asked questions. Cover other "
            "topics, or other sides of the same skills.",
        ),
        (
            "human",
            "Vacancy: {title} | {company}\nRequired skills: {skills}\n"
            "Vacancy text:\n{vacancy_text}\n\n"
            "CV skills that match: {matched}\nRequired skills missing in CV: {missing}\n\n"
            "CV excerpt:\n{cv_text}\n\n"
            "Already asked questions:\n{asked}",
        ),
    ]
)


def build_interview_chain(llm=None):
    if llm is None:
        llm = ChatGoogleGenerativeAI(
            model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
            temperature=0.8,  # yüksək olanda suallar daha müxtəlif alınır
            timeout=90,
            max_retries=3,
        )
    return PROMPT | llm.with_structured_output(InterviewPrep)
