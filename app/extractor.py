import os

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI

from app.schemas import VacancyData

SYSTEM_PROMPT = """You extract structured data from a job vacancy text.
The text may be in Azerbaijani, English or Russian. Read it carefully and fill the fields.

Rules:
- Use ONLY information that is written in the text. Never guess or invent.
- If a field is not mentioned, return null (for skills return an empty list).
- title: the job title as written (keep the original language).
- company: the employer name, if it is stated.
- skills: technical skills, tools, languages and frameworks that the vacancy asks for
  (e.g. "Python", "FastAPI", "SQL", "Docker"). Write each in its common English form,
  without duplicates. Do NOT include soft skills such as "teamwork" or "communication".
  If a skill is only a plus ("üstünlük", "nice to have", "advantage"), still include it.
- salary_min / salary_max: plain integers. If only one amount is given, put it in both.
  "razılaşma ilə" (negotiable) is NOT a number: return null.
- currency: AZN, USD or EUR, only if a salary amount is given.
- is_remote: true if remote work is allowed, false if it is clearly on-site, null if not stated.
- location: city or country if stated.
- seniority: the level of the job, decided in this order:
  1. A level word in the title or text. intern: "intern", "təcrübəçi", "стажёр".
     junior: "junior", "kiçik mütəxəssis", "младший". middle: "middle", "mid-level".
     senior: "senior", "lead", "head", "böyük mütəxəssis", "baş mütəxəssis", "старший".
     The plain word "mütəxəssis" or "specialist" is NOT a level.
  2. No level word: the minimum years of experience asked. Up to 1 year or "no experience
     needed" is junior, 2-4 years is middle, 5 or more is senior.
  3. Neither is written: "unknown".
  If the vacancy is open to several levels, choose the LOWEST one.
- experience_min / experience_max: total years of work experience asked, whole numbers.
  "3+ years" or "minimum 3 il" is min 3, max null. "2-3 years" is min 2, max 3. Less than a
  year is min 0, max 1. "No experience needed" is min 0, max 0. If there are separate years
  for single tools, use the overall requirement. For several levels use the LOWEST one.
- age_min / age_max: age limits for the CANDIDATE ("Yaş: 25-40" is 25 and 40). The age of
  the company or the team is NOT this. Not written: null.
"""

PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", SYSTEM_PROMPT),
        ("human", "Vacancy text:\n\n{text}"),
    ]
)


def build_chain(llm=None):
    """Zəncir: prompt -> Gemini -> VacancyData (Pydantic obyekti)."""
    if llm is None:
        llm = ChatGoogleGenerativeAI(
            model=os.environ.get("GEMINI_MODEL", "gemini-3.7-flash"),
            temperature=0,  # eyni mətn həmişə eyni nəticə versin
            timeout=30,  # Gemini cavab vermirsə 120 san. gözləmə, 30 san.-dən sonra kəs
            max_retries=3,  # 503/504 kimi müvəqqəti xətalarda özü təkrar cəhd etsin
        )
    return PROMPT | llm.with_structured_output(VacancyData)
