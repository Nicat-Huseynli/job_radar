import os
import re
from typing import Literal

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field


def _llm(temperature: float = 0):
    return ChatGoogleGenerativeAI(
        model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
        temperature=temperature,
        timeout=60,
        max_retries=3,
    )


# ---------- 1. Router: sual hansı yola getsin? ----------
class Route(BaseModel):
    route: Literal["sql", "rag"] = Field(description="'sql' və ya 'rag'")


ROUTER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Classify the user's question about job vacancies into one route.\n"
            "- 'sql': statistics, counting, ranking, filtering by structured fields: "
            "top N vacancies by match score, most requested skills, most common missing "
            "skills, how many are remote, salary ranges, how many junior or senior vacancies, which company has most vacancies, "
            "job applications sent and their status.\n"
            "- 'rag': questions about the content of a specific vacancy or the CV: "
            "what a vacancy requires, responsibilities, whether the CV has some experience, "
            "explain a requirement.\n"
            "Answer with the route only.",
        ),
        ("human", "{question}"),
    ]
)


def build_router_chain(llm=None):
    return ROUTER_PROMPT | (llm or _llm()).with_structured_output(Route)


# ---------- 2. Text-to-SQL ----------
class SqlQuery(BaseModel):
    sql: str = Field(description="Tək bir PostgreSQL SELECT sorğusu")


SCHEMA = """
Table vacancies(id, title, company, skills text[], salary_min int, salary_max int,
                currency, is_remote bool, location, seniority text, experience_min int,
                experience_max int, age_min int, age_max int, source_url, created_at,
                suspicion_level text, suspicion_score int 0-100)
matches and applications contain only the rows of the person who asks.
Table matches(id, vacancy_id -> vacancies.id, cv_id, score int 0-100,
              coverage float, similarity float,
              matched text[], missing text[], created_at)
Table applications(id, vacancy_id -> vacancies.id, status text, applied_at, status_changed_at)
applications.status is 'göndərildi', 'cavab gözlənilir', 'müsahibə' or 'rədd'.
Notes: 'matched' = vacancy skills the CV covers, 'missing' = vacancy skills the CV lacks.
seniority is 'intern', 'junior', 'middle', 'senior' or 'unknown' (not stated); NULL means not checked yet.
experience_* are the years asked and age_* the candidate age limits; NULL means not stated.
suspicion_level is 'normal', 'diqqət' or 'şübhəli'; NULL means not checked yet.
To count skills use unnest(), e.g. SELECT s, COUNT(*) FROM vacancies, unnest(skills) s GROUP BY s.
"""

SQL_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You write ONE PostgreSQL SELECT query that answers the question, using only "
            "this schema:\n{schema}\n"
            "Rules: SELECT only, no semicolon, no comments, use only the tables and "
            "columns above, add ORDER BY and LIMIT when it makes sense. "
            "Return only the query.",
        ),
        ("human", "{question}"),
    ]
)


def build_sql_chain(llm=None):
    return SQL_PROMPT.partial(schema=SCHEMA) | (llm or _llm()).with_structured_output(SqlQuery)


FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|call|do|"
    r"execute|vacuum|set|set_config|current_setting|pg_[a-z_]+|information_schema)\b",
    re.IGNORECASE,
)
MAX_ROWS = 50


def validate_sql(query: str) -> str:
    """İkinci müdafiə xətti: yalnız tək SELECT. Əsas qoruma baza istifadəçisinin oxu-yalnız icazəsidir."""
    q = query.strip().rstrip(";").strip()
    if ";" in q or "--" in q or "/*" in q:
        raise ValueError("Yalnız tək sorğu icazəlidir.")
    if not re.match(r"^(select|with)\b", q, re.IGNORECASE):
        raise ValueError("Yalnız SELECT sorğusu icazəlidir.")
    if FORBIDDEN.search(q):
        raise ValueError("Sorğuda qadağan olunmuş söz var.")
    return f"SELECT * FROM ({q}) AS result LIMIT {MAX_ROWS}"


# ---------- 3. Nəticəni cavaba çevir ----------
ANSWER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Answer the user's question in Azerbaijani, keeping technical terms in English. "
            "Use ONLY the query result below. If it is empty, say there is no data yet. "
            "Be short and clear.",
        ),
        ("human", "Question: {question}\n\nQuery result:\n{rows}"),
    ]
)


def build_sql_answer_chain(llm=None):
    return ANSWER_PROMPT | (llm or _llm(0.2)) | StrOutputParser()


def format_rows(rows: list[dict]) -> str:
    if not rows:
        return "(boşdur)"
    return "\n".join(", ".join(f"{k}={v}" for k, v in row.items()) for row in rows)
