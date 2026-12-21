from datetime import datetime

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
