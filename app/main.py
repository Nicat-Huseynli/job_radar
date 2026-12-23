import time
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.dedupe import find_duplicate
from app.cache import bump_version, cache_get, cache_set
from app.cv import pdf_to_text, split_text
from app.embeddings import embed, embed_many, embed_question, vacancy_text
from app.rag import build_answer_chain, format_context, retrieve
from app.matcher import build_cv_chain, build_match_chain, get_cv_skills, score_vacancy
from app.models import Cv, CvChunk, Match, Vacancy
from app.extractor import build_chain
from app.db_readonly import ensure_readonly_role, readonly_engine
from app.router import (
    build_router_chain,
    build_sql_answer_chain,
    build_sql_chain,
    format_rows,
    validate_sql,
)
from app.skills import normalize_skills
from app.schemas import ChatRequest, ChatResponse, MatchOut, MissingSkill, AskRequest, AskResponse, AskSource, CvOut, ExtractRequest, ExtractResult, VacancyCreate, VacancyOut


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Proqram başlayanda pgvector-u açır, cədvəlləri yaradır (artıq varsa, toxunmur).
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    # Köhnə cədvəldə embedding sütunu yoxdursa, əlavə edir.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS embedding vector(768)"))
        conn.execute(text("ALTER TABLE cvs ADD COLUMN IF NOT EXISTS skills text[]"))
    ensure_readonly_role()  # SQL yolu üçün yalnız oxuya bilən istifadəçi
    yield


app = FastAPI(title="İş Radarı", lifespan=lifespan)


@lru_cache
def get_router_chain():
    return build_router_chain()


@lru_cache
def get_sql_chain():
    return build_sql_chain()


@lru_cache
def get_sql_answer_chain():
    return build_sql_answer_chain()


@lru_cache
def get_cv_chain():
    return build_cv_chain()


@lru_cache
def get_match_chain():
    return build_match_chain()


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
    bump_version()
    return vacancy


@app.get("/vacancies", response_model=list[VacancyOut])
def list_vacancies(db: Session = Depends(get_db)):
    return db.scalars(select(Vacancy).order_by(Vacancy.created_at.desc())).all()


@app.post("/vacancies/extract", response_model=ExtractResult)
def extract_vacancy(req: ExtractRequest, db: Session = Depends(get_db)):
    """Mətni Gemini ilə oxuyur, dublikat deyilsə bazaya yazır."""
    try:
        extracted = get_chain().invoke({"text": req.text})
        extracted.skills = normalize_skills(extracted.skills)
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
    bump_version()
    return ExtractResult(duplicate=False, vacancy=vacancy)


@app.post("/vacancies/embed-missing")
def embed_missing(db: Session = Depends(get_db)):
    """Embedding-i olmayan köhnə vakansiyalara embedding yazır (bir dəfəlik)."""
    rows = db.scalars(select(Vacancy).where(Vacancy.embedding.is_(None))).all()
    for v in rows:
        v.embedding = embed(vacancy_text(v.title, v.company, v.skills, v.raw_text))
    db.commit()
    bump_version()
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
    bump_version()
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


def match_out(match: Match, vacancy: Vacancy) -> MatchOut:
    return MatchOut(
        vacancy_id=vacancy.id,
        title=vacancy.title,
        company=vacancy.company,
        score=match.score,
        coverage=match.coverage,
        similarity=match.similarity,
        matched=match.matched,
        missing=match.missing,
    )


def latest_cv(db: Session) -> Cv:
    cv = db.scalar(select(Cv).order_by(Cv.id.desc()))
    if not cv:
        raise HTTPException(status_code=409, detail="Əvvəl CV yüklə (POST /cv).")
    return cv


def score_with_gemini(db: Session, vacancy: Vacancy, cv: Cv) -> MatchOut:
    if vacancy.embedding is None:
        raise HTTPException(status_code=409, detail="Əvvəl POST /vacancies/embed-missing işlət.")
    try:
        cv_skills = get_cv_skills(db, cv, get_cv_chain())
        match = score_vacancy(db, vacancy, cv, cv_skills, get_match_chain())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    bump_version()
    return match_out(match, vacancy)


@app.post("/vacancies/{vacancy_id}/score", response_model=MatchOut)
def score_one(vacancy_id: int, db: Session = Depends(get_db)):
    """Bir vakansiyanın CV ilə uyğunluq balını (0-100) və çatmayan bacarıqları hesablayır."""
    vacancy = db.get(Vacancy, vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Vakansiya tapılmadı.")
    return score_with_gemini(db, vacancy, latest_cv(db))


@app.post("/score-all", response_model=list[MatchOut])
def score_all(db: Session = Depends(get_db)):
    """Bütün vakansiyaları qiymətləndirir (hər biri üçün bir Gemini çağırışı)."""
    cv = latest_cv(db)
    vacancies = db.scalars(select(Vacancy).order_by(Vacancy.id)).all()
    results = [score_with_gemini(db, v, cv) for v in vacancies]
    return sorted(results, key=lambda m: m.score, reverse=True)


@app.get("/matches", response_model=list[MatchOut])
def top_matches(limit: int = 5, min_score: int = 0, db: Session = Depends(get_db)):
    """Ən uyğun vakansiyalar, baldan yüksəkdən aşağıya (sual 1: bu gün ən uyğun 5 vakansiya)."""
    rows = db.execute(
        select(Match, Vacancy)
        .join(Vacancy, Vacancy.id == Match.vacancy_id)
        .where(Match.score >= min_score)
        .order_by(Match.score.desc())
        .limit(limit)
    ).all()
    return [match_out(m, v) for m, v in rows]


@app.get("/missing-skills", response_model=list[MissingSkill])
def missing_skills(limit: int = 10, db: Session = Depends(get_db)):
    """Vakansiyalarda ən çox istənilən, amma CV-də olmayan bacarıqlar (sual 3)."""
    rows = db.execute(
        text(
            "SELECT skill, COUNT(*) AS n FROM matches, unnest(missing) AS skill "
            "GROUP BY skill ORDER BY n DESC, skill LIMIT :limit"
        ),
        {"limit": limit},
    ).all()
    return [MissingSkill(skill=r.skill, count=r.n) for r in rows]


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, db: Session = Depends(get_db)):
    """Router: statistik suallar SQL-ə, məzmun sualları RAG-a gedir. Cavablar Redis-də saxlanır."""
    started = time.perf_counter()
    cached = cache_get(req.question)
    if cached:
        cached["cached"] = True
        cached["took_ms"] = round((time.perf_counter() - started) * 1000)
        return ChatResponse(**cached)

    response = run_chat(req, db)
    response.took_ms = round((time.perf_counter() - started) * 1000)
    cache_set(req.question, response.model_dump())
    return response


def run_chat(req: ChatRequest, db: Session) -> ChatResponse:
    """Keşdə olmayan sual üçün həqiqi iş: router, sonra SQL və ya RAG."""
    try:
        route = get_router_chain().invoke({"question": req.question}).route
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    if route == "rag":
        result = ask(AskRequest(question=req.question), db)
        return ChatResponse(route="rag", answer=result.answer, sources=result.sources)

    # SQL yolu
    if readonly_engine is None:
        raise HTTPException(
            status_code=409, detail="SQL yolu üçün .env-də READONLY_DB_PASSWORD yaz."
        )
    try:
        query = get_sql_chain().invoke({"question": req.question}).sql
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    try:
        safe_query = validate_sql(query)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"{e} Yaradılan sorğu: {query}")
    try:
        with readonly_engine.connect() as conn:
            rows = [dict(r) for r in conn.execute(text(safe_query)).mappings().all()]
    except Exception as e:
        raise HTTPException(
            status_code=400, detail=f"SQL xətası: {str(e)[:200]}. Sorğu: {query}"
        )
    try:
        answer = get_sql_answer_chain().invoke({"question": req.question, "rows": format_rows(rows)})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    return ChatResponse(route="sql", answer=answer, sql=query)
