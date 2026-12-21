from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.models import Vacancy
from app.extractor import build_chain
from app.schemas import ExtractRequest, VacancyCreate, VacancyOut


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Proqram başlayanda cədvəlləri yaradır (artıq varsa, toxunmur).
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="İş Radarı", lifespan=lifespan)


@lru_cache
def get_chain():
    # Zənciri ilk istifadədə bir dəfə qurur, sonra təkrar istifadə edir.
    return build_chain()


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


@app.post("/vacancies", response_model=VacancyOut)
def create_vacancy(data: VacancyCreate, db: Session = Depends(get_db)):
    vacancy = Vacancy(**data.model_dump())
    db.add(vacancy)
    db.commit()
    db.refresh(vacancy)
    return vacancy


@app.get("/vacancies", response_model=list[VacancyOut])
def list_vacancies(db: Session = Depends(get_db)):
    return db.scalars(select(Vacancy).order_by(Vacancy.created_at.desc())).all()


@app.post("/vacancies/extract", response_model=VacancyOut)
def extract_vacancy(req: ExtractRequest, db: Session = Depends(get_db)):
    """Vakansiya mətnini Gemini ilə oxuyur, məlumatı ayırır və bazaya yazır."""
    try:
        extracted = get_chain().invoke({"text": req.text})
    except Exception as e:
        # Gemini cavab verməsə, 500 əvəzinə aydın 502 xətası qaytarırıq.
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    vacancy = Vacancy(**extracted.model_dump(), raw_text=req.text, source_url=req.source_url)
    db.add(vacancy)
    db.commit()
    db.refresh(vacancy)
    return vacancy
