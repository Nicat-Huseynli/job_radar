from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.dedupe import find_duplicate
from app.cv import pdf_to_text, split_text
from app.embeddings import embed, embed_many, embed_question, vacancy_text
from app.rag import build_answer_chain, format_context, retrieve
from app.models import Cv, CvChunk, Vacancy
from app.extractor import build_chain
from app.schemas import AskRequest, AskResponse, AskSource, CvOut, ExtractRequest, ExtractResult, VacancyCreate, VacancyOut


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Proqram başlayanda pgvector-u açır, cədvəlləri yaradır (artıq varsa, toxunmur).
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    # Köhnə cədvəldə embedding sütunu yoxdursa, əlavə edir.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS embedding vector(768)"))
    yield


app = FastAPI(title="İş Radarı", lifespan=lifespan)


@lru_cache
def get_answer_chain():
    return build_answer_chain()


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


@app.post("/vacancies/extract", response_model=ExtractResult)
def extract_vacancy(req: ExtractRequest, db: Session = Depends(get_db)):
    """Mətni Gemini ilə oxuyur, dublikat deyilsə bazaya yazır."""
    try:
        extracted = get_chain().invoke({"text": req.text})
        embedding = embed(
            vacancy_text(extracted.title, extracted.company, extracted.skills, req.text)
        )
    except Exception as e:
        # Gemini cavab verməsə, 500 əvəzinə aydın 502 xətası qaytarırıq.
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    existing = find_duplicate(db, req.source_url, embedding)
    if existing:
        return ExtractResult(duplicate=True, vacancy=existing)

    vacancy = Vacancy(
        **extracted.model_dump(), raw_text=req.text, source_url=req.source_url, embedding=embedding
    )
    db.add(vacancy)
    db.commit()
    db.refresh(vacancy)
    return ExtractResult(duplicate=False, vacancy=vacancy)


@app.post("/vacancies/embed-missing")
def embed_missing(db: Session = Depends(get_db)):
    """Embedding-i olmayan köhnə vakansiyalara embedding yazır (bir dəfəlik)."""
    rows = db.scalars(select(Vacancy).where(Vacancy.embedding.is_(None))).all()
    for v in rows:
        v.embedding = embed(vacancy_text(v.title, v.company, v.skills, v.raw_text))
    db.commit()
    return {"updated": len(rows)}


def cv_out(db: Session, cv: Cv) -> CvOut:
    count = db.scalar(select(func.count()).select_from(CvChunk).where(CvChunk.cv_id == cv.id))
    return CvOut(id=cv.id, filename=cv.filename, chunk_count=count, preview=cv.text[:300])


@app.post("/cv", response_model=CvOut)
def upload_cv(file: UploadFile, db: Session = Depends(get_db)):
    """CV PDF-ini yükləyir: mətni çıxarır, hissələrə bölür, vektorlaşdırıb bazaya yazır."""
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Yalnız PDF fayl yüklə.")

    cv_text = pdf_to_text(file.file.read())
    if len(cv_text) < 50:
        raise HTTPException(
            status_code=422,
            detail="PDF-dən mətn oxunmadı (fayl skan edilmiş şəkil ola bilər).",
        )

    chunks = split_text(cv_text)
    try:
        vectors = embed_many(chunks)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    # Köhnə CV-ni silir, yenisini yazır.
    db.execute(delete(CvChunk))
    db.execute(delete(Cv))
    cv = Cv(filename=file.filename, text=cv_text)
    db.add(cv)
    db.flush()  # cv.id almaq üçün
    for i, (content, vector) in enumerate(zip(chunks, vectors)):
        db.add(CvChunk(cv_id=cv.id, position=i, content=content, embedding=vector))
    db.commit()
    return cv_out(db, cv)


@app.get("/cv", response_model=CvOut)
def get_cv(db: Session = Depends(get_db)):
    cv = db.scalar(select(Cv).order_by(Cv.id.desc()))
    if not cv:
        raise HTTPException(status_code=404, detail="CV hələ yüklənməyib.")
    return cv_out(db, cv)


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, db: Session = Depends(get_db)):
    """RAG: suala ən yaxın vakansiyaları və CV parçalarını tapır, Gemini onlara əsasən cavab verir."""
    try:
        question_vec = embed_question(req.question)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    vacancies, chunks = retrieve(db, question_vec)
    vac_text, cv_text = format_context(vacancies, chunks)
    try:
        answer = get_answer_chain().invoke(
            {"question": req.question, "vacancies": vac_text, "cv": cv_text}
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    sources = [
        AskSource(id=v.id, title=v.title, company=v.company, distance=round(d, 4))
        for v, d in vacancies
    ]
    return AskResponse(answer=answer, sources=sources)
