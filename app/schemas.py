from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class VacancyData(BaseModel):
    """Vakansiya mətnindən ayrılan məlumat. 3-cü hissədə Gemini məhz bu formada cavab verəcək."""

    title: str = Field(description="Vəzifənin adı, məsələn 'Python Developer'")
    company: str | None = Field(None, description="Şirkətin adı")
    skills: list[str] = Field(default_factory=list, description="Tələb olunan bacarıqlar")
    salary_min: int | None = Field(None, description="Minimum maaş, rəqəm kimi")
    salary_max: int | None = Field(None, description="Maksimum maaş, rəqəm kimi")
    currency: str | None = Field(None, description="Valyuta, məsələn AZN, USD")
    is_remote: bool | None = Field(None, description="Uzaqdan iş mümkündürsə True")
    location: str | None = Field(None, description="Şəhər və ya ölkə")


class VacancyCreate(VacancyData):
    """API-yə göndərilən vakansiya: ayrılmış məlumat + orijinal mətn."""

    raw_text: str
    source_url: str | None = None


class ExtractRequest(BaseModel):
    """Yapışdırılmış vakansiya mətni (və varsa linki)."""

    text: str = Field(min_length=30)
    source_url: str | None = None


class VacancyOut(VacancyCreate):
    """API-nin geri qaytardığı vakansiya."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    suspicion_level: str | None = None  # "normal", "diqqət", "şübhəli"; None: yoxlanmayıb
    suspicion_signals: list["SuspicionSignal"] | None = None


class ExtractResult(BaseModel):
    """Ayırma nəticəsi: dublikatdırsa, mövcud vakansiya qaytarılır və heç nə yazılmır."""

    duplicate: bool
    vacancy: VacancyOut


class CvOut(BaseModel):
    id: int
    filename: str
    chunk_count: int
    preview: str


class AskRequest(BaseModel):
    question: str = Field(min_length=3)


class AskSource(BaseModel):
    id: int
    title: str
    company: str | None
    distance: float  # 0-a nə qədər yaxındırsa, suala o qədər uyğundur


class AskResponse(BaseModel):
    answer: str
    sources: list[AskSource]


class MatchOut(BaseModel):
    vacancy_id: int
    title: str
    company: str | None
    score: int
    coverage: float | None
    similarity: float
    matched: list[str]
    missing: list[str]
    suspicion_level: str | None = None


class MissingSkill(BaseModel):
    skill: str
    count: int


class ChatRequest(BaseModel):
    question: str = Field(min_length=3)


class ChatResponse(BaseModel):
    route: str  # "sql" və ya "rag"
    answer: str
    sql: str | None = None  # SQL yolunda yaradılan sorğu (yoxlamaq üçün)
    sources: list[AskSource] = []  # RAG yolunda tapılan vakansiyalar
    cached: bool = False  # cavab Redis-dən gəlibsə True
    took_ms: int = 0  # sorğunun neçə millisaniyə çəkdiyi


class InterviewQuestionOut(BaseModel):
    kind: str
    skill: str | None
    question: str
    sample_answer: str


class InterviewOut(BaseModel):
    vacancy_id: int
    title: str
    score: int
    questions: list[InterviewQuestionOut]


class DocumentOut(BaseModel):
    vacancy_id: int
    kind: str  # "cv" və ya "letter"
    language: str  # "az", "en" və ya "ru"
    content: str


class CheckTextRequest(BaseModel):
    text: str = Field(min_length=30)


class SuspicionSignal(BaseModel):
    type: str
    label: str
    quote: str  # əlaməti göstərən sitat


class SuspicionOut(BaseModel):
    level: str
    score: int
    signals: list[SuspicionSignal]


class VacancySuspicionOut(SuspicionOut):
    vacancy_id: int
    title: str


ApplicationStatus = Literal["göndərildi", "cavab gözlənilir", "müsahibə", "rədd"]


class ApplicationIn(BaseModel):
    status: ApplicationStatus = "göndərildi"
    note: str | None = None


class ApplicationOut(BaseModel):
    id: int
    vacancy_id: int
    title: str
    company: str | None
    source_url: str | None
    status: str
    note: str | None
    applied_at: datetime
    status_changed_at: datetime
    days_in_status: int  # bu statusda neçə gündür


class AlertOut(BaseModel):
    kind: Literal["match", "reminder"]
    text: str  # Telegram mesajının hazır mətni (HTML)
    ack_path: str  # göndəriləndən sonra çağırılacaq ünvan


class ProcessNewOut(BaseModel):
    scored: int
    checked: int
    errors: list[str]
