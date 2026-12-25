import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


# "unknown": elanda nə səviyyə, nə də təcrübə ili yazılıb.
Seniority = Literal["intern", "junior", "middle", "senior", "unknown"]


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
    seniority: Seniority = Field("unknown", description="Elanın səviyyəsi")
    experience_min: int | None = Field(None, description="Tələb olunan təcrübə, ən azı neçə il")
    experience_max: int | None = Field(None, description="Tələb olunan təcrübə, ən çoxu neçə il")
    age_min: int | None = Field(None, description="Namizədin ən az yaşı")
    age_max: int | None = Field(None, description="Namizədin ən çox yaşı")


class VacancyCreate(VacancyData):
    """API-yə göndərilən vakansiya: ayrılmış məlumat + orijinal mətn."""

    raw_text: str
    source_url: str | None = None


class ExtractRequest(BaseModel):
    """Vakansiyanın mətni və ya linki. Yalnız link verilsə, mətn səhifədən oxunur."""

    text: str | None = Field(None, min_length=30, max_length=50_000)
    source_url: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def text_or_link(self):
        if not self.text and not self.source_url:
            raise ValueError("Vakansiyanın mətnini və ya linkini yaz.")
        return self


class VacancyOut(VacancyCreate):
    """API-nin geri qaytardığı vakansiya."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    seniority: Seniority | None = None  # None: köhnə vakansiyadır, səviyyəsi hələ təyin olunmayıb
    suspicion_level: str | None = None  # "normal", "diqqət", "şübhəli"; None: yoxlanmayıb
    suspicion_signals: list["SuspicionSignal"] | None = None
    age_warning: str | None = None  # yaş tələbi sənə uyğun deyilsə, səbəbi
    level_warning: str | None = None  # elanın səviyyəsi səninkindən fərqlidirsə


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
    seniority: Seniority | None = None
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
    detailed: int  # səviyyəsi, təcrübəsi və yaşı oxunan köhnə vakansiyalar
    errors: list[str]


class ProfileIn(BaseModel):
    birth_year: int | None = Field(None, ge=1940, le=2015)  # boş göndərilsə, silinir
    level: Literal["intern", "junior", "middle", "senior"] | None = None  # boşdursa, CV-dən tapılır


class PlanIn(BaseModel):
    weeks: int = Field(4, ge=1, le=8)
    hours_per_week: int = Field(8, ge=2, le=40)


class TaskLink(BaseModel):
    kind: Literal["doc", "search", "video"]
    title: str
    url: str


class LessonSectionOut(BaseModel):
    title: str
    text: str
    code: str


class LessonOut(BaseModel):
    summary: str
    sections: list[LessonSectionOut]
    mistakes: list[str]


class PlanTask(BaseModel):
    text: str
    done: bool
    note: str = ""
    links: list[TaskLink] = []
    lesson: LessonOut | None = None  # tapşırığa ilk dəfə basanda yazılır


class PlanWeek(BaseModel):
    skill: str
    vacancies: int  # bacarığı neçə vakansiya istəyir
    goal: str
    tasks: list[PlanTask]
    check: str


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    hours_per_week: int
    weeks: list[PlanWeek]
    created_at: datetime


class TaskRef(BaseModel):
    plan_id: int
    week: int = Field(ge=0)  # sıra nömrəsi, 0-dan başlayır
    task: int = Field(ge=0)


class TaskPatchIn(TaskRef):
    """Yalnız göndərilən sahə dəyişir."""

    done: bool | None = None
    note: str | None = Field(None, max_length=3000)


class LessonIn(TaskRef):
    refresh: bool = False  # True: saxlanmış dərsi yenidən yaz


class CoachIn(BaseModel):
    plan_id: int
    mode: Literal["quiz", "planner", "interview"]
    week: int | None = Field(None, ge=0)  # yoxlama və müsahibə üçün
    task: int | None = Field(None, ge=0)  # yalnız yoxlama üçün
    message: str | None = Field(None, min_length=1, max_length=2000)
    restart: bool = False

    @model_validator(mode="after")
    def needs_place(self):
        if self.mode != "planner" and self.week is None:
            raise ValueError("week yazılmalıdır.")
        if self.mode == "quiz" and self.task is None:
            raise ValueError("task yazılmalıdır.")
        return self


class TaskPick(BaseModel):
    week: int
    task: int


class CoachMessage(BaseModel):
    role: Literal["user", "bot"]
    text: str
    picks: list[TaskPick] = []  # köməkçinin seçdiyi tapşırıqlar


class CoachOut(BaseModel):
    messages: list[CoachMessage]
    finished: bool = False  # yoxlama bitibmi
    passed: bool | None = None


class WeekRef(BaseModel):
    plan_id: int
    week: int = Field(ge=0)


class CvLineOut(BaseModel):
    skill: str
    line: str
    tasks: int
    checked: int  # neçə tapşırıqda köməkçinin yoxlamasından keçilib


class LearnedIn(WeekRef):
    line: str = Field(min_length=5, max_length=500)


class LearnedOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    skill: str
    line: str


class LearnedList(BaseModel):
    learned: list[LearnedOut]
    known: list[str]  # CV-də olan bütün bacarıqlar


class RescoredVacancy(BaseModel):
    vacancy_id: int
    title: str
    old_score: int


class LearnedChange(BaseModel):
    skill: str
    line: str
    rescored: list[RescoredVacancy]  # balı yenidən hesablanmalı vakansiyalar


class RoleOut(BaseModel):
    title: str
    words: list[str]  # elanın linkində axtarılan sözlər


class RolesIn(BaseModel):
    titles: list[str] = Field(max_length=20)  # saxlanılan vəzifələr, qalanları silinir


class FoundOut(BaseModel):
    at: datetime
    ids: list[int]  # axtarış vaxtı saytlarda olan uyğun vakansiyalar


class CollectOut(BaseModel):
    added: list[str]  # əlavə olunan vakansiyaların adları
    read: int  # bu dəfə açılan səhifələr
    duplicates: int
    expired: int  # son müraciət tarixi keçib
    unclear: int  # tələbləri yazılmayıb
    waiting: int  # növbəti axtarışa qalan uyğun linklər
    errors: list[str]


# ---------- Hesab ----------
# SecretStr: obyekt loga və ya xəta mətninə düşsə, parolun yerinə ********** yazılır.
Password = Annotated[SecretStr, Field(max_length=128)]


class LoginIn(BaseModel):
    username: str = Field(max_length=30)
    password: Password

    @field_validator("username")
    @classmethod
    def clean_username(cls, value: str) -> str:
        return value.strip().lower()


def check_new_password(password: SecretStr, username: str = "") -> None:
    value = password.get_secret_value()
    if len(value) < 10:
        raise ValueError("Parol ən azı 10 simvol olsun.")
    if len(set(value)) < 5 or (username and username in value.lower()):
        raise ValueError("Parol çox sadədir: istifadəçi adını və təkrarlanan simvolları yazma.")


class RegisterIn(LoginIn):
    @model_validator(mode="after")
    def check(self):
        if not re.fullmatch(r"[a-z0-9_.-]{3,30}", self.username):
            raise ValueError("İstifadəçi adı 3-30 simvol olsun: ingilis hərfləri, rəqəm, nöqtə, tire.")
        check_new_password(self.password, self.username)
        return self


class PasswordIn(BaseModel):
    password: Password


class PasswordChangeIn(BaseModel):
    current: Password
    new: Password

    @field_validator("new")
    @classmethod
    def check(cls, value: SecretStr) -> SecretStr:
        check_new_password(value)
        return value


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    username: str
    is_owner: bool
