import time
from collections import Counter
from contextlib import asynccontextmanager
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from threading import Lock

from fastapi import Depends, FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app import auth
from app.database import Base, SessionLocal, engine, get_db
from app.age import age_warning, get_birth_year
from app.alerts import ALERT_MIN_SCORE, pending_alerts
from app.applications import REMINDER_DAYS, due_reminders, list_applications, now, set_status
from app import coach, learned
from app.dedupe import find_duplicate
from app.cache import bump_version, cache_get, cache_set
from app.collector import MAX_PAGES, collect, online_now
from app.cv import pdf_to_text, split_text
from app.embeddings import embed, embed_many, embed_question, vacancy_text
from app.rag import build_answer_chain, format_context, retrieve
from app.documents import build_cv_writer, build_letter_writer, find_claimed_missing
from app.interview import ASKED_LIMIT, INTERVIEW_MIN_SCORE, build_interview_chain
from app.matcher import build_cv_chain, build_match_chain, get_cv_skills, score_vacancy
from app.learning import build_learning_chain, make_weeks, pick_skills
from app.lesson import build_lesson_chain, write_lesson
from app.links import make_links
from app.models import EXTRACT_VERSION, Application, CoachChat, Cv, CvChunk, Document, InterviewPrep, LearnedSkill, LearningPlan, Match, User, Vacancy
from app.ownership import add_user_columns
from app.extractor import build_chain
from app.level import build_level_chain, get_level, level_warning
from app.page import PageError, fetch_vacancy_text
from app.db_readonly import ensure_readonly_role, readonly_engine, run_readonly
from app.protection import protect
from app.roles import build_roles_chain, find_roles
from app.router import (
    build_router_chain,
    build_sql_answer_chain,
    build_sql_chain,
    format_rows,
    validate_sql,
)
from app.skills import normalize_skills
from app.suspicion import build_suspicion_chain, check_text
from app.schemas import CoachIn, CoachOut, CollectOut, CvLineOut, FoundOut, RoleOut, RolesIn, LearnedChange, LearnedIn, LearnedList, WeekRef, LessonIn, ProfileIn, PlanIn, PlanOut, TaskPatchIn, TaskRef, AlertOut, ProcessNewOut, ApplicationIn, ApplicationOut, ApplicationStatus, CheckTextRequest, SuspicionOut, VacancySuspicionOut, DocumentOut, InterviewOut, ChatRequest, ChatResponse, MatchOut, MissingSkill, AskRequest, AskResponse, AskSource, CvOut, ExtractRequest, ExtractResult, VacancyCreate, VacancyOut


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
        conn.execute(text("ALTER TABLE cvs ADD COLUMN IF NOT EXISTS roles jsonb"))
        conn.execute(text("ALTER TABLE cvs ADD COLUMN IF NOT EXISTS level varchar(20)"))
        conn.execute(text("ALTER TABLE cvs ADD COLUMN IF NOT EXISTS found jsonb"))
        conn.execute(text("ALTER TABLE seen_links ADD COLUMN IF NOT EXISTS vacancy_id integer REFERENCES vacancies(id) ON DELETE SET NULL"))
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS suspicion_level varchar(20)"))
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS suspicion_score integer"))
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS suspicion_signals jsonb"))
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS notified_at timestamptz"))
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS seniority varchar(20)"))
        for column in ("experience_min", "experience_max", "age_min", "age_max"):
            conn.execute(text(f"ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS {column} integer"))
        conn.execute(text("ALTER TABLE vacancies ADD COLUMN IF NOT EXISTS extract_version integer NOT NULL DEFAULT 0"))
        conn.execute(text("ALTER TABLE interview_preps ADD COLUMN IF NOT EXISTS asked jsonb"))
        add_user_columns(conn)
    ensure_readonly_role()  # SQL yolu üçün yalnız oxuya bilən istifadəçi
    yield


# require_login hər endpoint-dən əvvəl işləyir. Girişsiz açılanlar: auth.PUBLIC_PATHS.
app = FastAPI(title="İş Radarı", lifespan=lifespan, dependencies=[Depends(auth.require_login)])
app.include_router(auth.router)
protect(app)

# Veb panel: http://localhost:8000 açanda app/static qovluğundakı səhifə gəlir.
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def panel():
    return FileResponse(STATIC_DIR / "index.html")


@lru_cache
def get_learning_chain():
    return build_learning_chain()


@lru_cache
def get_coach_chains():
    return coach.build_coach_chains()


@lru_cache
def get_cv_line_chain():
    return learned.build_cv_line_chain()


@lru_cache
def get_lesson_chain():
    return build_lesson_chain()


@lru_cache
def get_suspicion_chain():
    return build_suspicion_chain()


@lru_cache
def get_cv_writer():
    return build_cv_writer()


@lru_cache
def get_letter_writer():
    return build_letter_writer()


@lru_cache
def get_interview_chain():
    return build_interview_chain()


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
def get_level_chain():
    return build_level_chain()


@lru_cache
def get_roles_chain():
    return build_roles_chain()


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
    birth_year, level = get_birth_year(db), get_level(db)
    vacancies = db.scalars(select(Vacancy).order_by(Vacancy.created_at.desc())).all()
    return [
        VacancyOut.model_validate(v).model_copy(
            update={"age_warning": age_warning(v, birth_year), "level_warning": level_warning(v, level)}
        )
        for v in vacancies
    ]


@app.get("/profile", response_model=ProfileIn)
def get_profile(db: Session = Depends(get_db)):
    return ProfileIn(birth_year=get_birth_year(db), level=get_level(db))


@app.put("/profile", response_model=ProfileIn)
def save_profile(req: ProfileIn, db: Session = Depends(get_db)):
    """Doğum ilini və səviyyəni saxlayır. Doğum ili yalnız öz bazanda qalır, Gemini-yə göndərilmir."""
    db.get(User, db.info["user_id"]).birth_year = req.birth_year
    cv = db.scalar(select(Cv).order_by(Cv.id.desc()))
    if cv:
        cv.level = req.level  # boşdursa, növbəti /process-new CV-dən yenidən tapır
    db.commit()
    return req


@app.post("/vacancies/extract", response_model=ExtractResult)
def extract_vacancy(req: ExtractRequest, db: Session = Depends(get_db)):
    """Mətni (və ya linkdəki səhifəni) Gemini ilə oxuyur, dublikat deyilsə bazaya yazır."""
    if req.source_url:  # bu link artıq bazadadırsa, saytı və Gemini-ni çağırmırıq
        existing = db.scalar(select(Vacancy).where(Vacancy.source_url == req.source_url))
        if existing:
            return ExtractResult(duplicate=True, vacancy=existing)

    raw_text = req.text
    if not raw_text:
        try:
            raw_text = fetch_vacancy_text(req.source_url)
        except PageError as e:
            raise HTTPException(status_code=422, detail=str(e))
    return save_vacancy(db, raw_text, req.source_url)


def save_vacancy(db: Session, raw_text: str, source_url: str | None, need_skills: bool = False) -> ExtractResult:
    """Mətni Gemini ilə oxuyur, dublikat deyilsə bazaya yazır.

    need_skills: tələbləri yazılmayan elanı qəbul etmir, onun balı təsadüfi çıxardı.
    """
    try:
        extracted = get_chain().invoke({"text": raw_text})
        extracted.skills = normalize_skills(extracted.skills)
        if need_skills and not extracted.skills:
            raise PageError("Elanda texniki tələblər yazılmayıb.")
        embedding = embed(
            vacancy_text(extracted.title, extracted.company, extracted.skills, raw_text)
        )
    except PageError:
        raise
    except Exception as e:
        # Gemini cavab verməsə, 500 əvəzinə aydın 502 xətası qaytarırıq.
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    existing = find_duplicate(db, source_url, embedding)
    if existing:
        return ExtractResult(duplicate=True, vacancy=existing)

    vacancy = Vacancy(
        **extracted.model_dump(), raw_text=raw_text, source_url=source_url, embedding=embedding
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


MAX_CV_BYTES = 5 * 1024 * 1024


def cv_out(db: Session, cv: Cv) -> CvOut:
    count = db.scalar(select(func.count()).select_from(CvChunk).where(CvChunk.cv_id == cv.id))
    return CvOut(id=cv.id, filename=cv.filename, chunk_count=count, preview=cv.text[:300])


@app.post("/cv", response_model=CvOut)
def upload_cv(file: UploadFile, db: Session = Depends(get_db)):
    """CV PDF-ini yükləyir: mətni çıxarır, hissələrə bölür, vektorlaşdırıb bazaya yazır."""
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Yalnız PDF fayl yüklə.")

    data = file.file.read(MAX_CV_BYTES + 1)
    if len(data) > MAX_CV_BYTES:
        raise HTTPException(status_code=413, detail="Fayl çox böyükdür, ən çoxu 5 MB olsun.")
    cv_text = pdf_to_text(data)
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

    # Köhnə CV-ni və ondan yaranmış sənədləri silir, yenisini yazır.
    db.execute(delete(Document))
    db.execute(delete(InterviewPrep))
    db.execute(delete(CvChunk))
    db.execute(delete(Cv))
    cv = Cv(filename=file.filename, text=cv_text)
    db.add(cv)
    db.flush()  # cv.id almaq üçün
    for i, (content, vector) in enumerate(zip(chunks, vectors)):
        db.add(CvChunk(cv_id=cv.id, position=i, content=content, embedding=vector))
    for row in learned.learned_rows(db):  # plandan öyrənilənlər yeni CV-də də qalır
        learned.add_chunk(db, cv, row)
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
        seniority=vacancy.seniority,
        suspicion_level=vacancy.suspicion_level,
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
        cv_skills = learned.known_skills(db, get_cv_skills(db, cv, get_cv_chain()))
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
    counts = Counter(skill for missing in db.scalars(select(Match.missing)) for skill in missing)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [MissingSkill(skill=skill, count=count) for skill, count in ranked]


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, db: Session = Depends(get_db)):
    """Router: statistik suallar SQL-ə, məzmun sualları RAG-a gedir. Cavablar Redis-də saxlanır."""
    started = time.perf_counter()
    user_id = db.info["user_id"]
    cached = cache_get(user_id, req.question)
    if cached:
        cached["cached"] = True
        cached["took_ms"] = round((time.perf_counter() - started) * 1000)
        return ChatResponse(**cached)

    response = run_chat(req, db)
    response.took_ms = round((time.perf_counter() - started) * 1000)
    cache_set(user_id, req.question, response.model_dump())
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
        rows = run_readonly(safe_query, db.info["user_id"])
    except Exception as e:
        raise HTTPException(
            status_code=400, detail=f"SQL xətası: {str(e)[:200]}. Sorğu: {query}"
        )
    try:
        answer = get_sql_answer_chain().invoke({"question": req.question, "rows": format_rows(rows)})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    return ChatResponse(route="sql", answer=answer, sql=query)


@app.post("/vacancies/{vacancy_id}/interview", response_model=InterviewOut)
def interview_prep(vacancy_id: int, refresh: bool = True, db: Session = Depends(get_db)):
    """Bal 70 və yuxarı vakansiya üçün müsahibə sualları hazırlayır, hər dəfə yenilərini (sonuncular üçün refresh=false)."""
    vacancy = db.get(Vacancy, vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Vakansiya tapılmadı.")
    match = db.scalar(select(Match).where(Match.vacancy_id == vacancy_id))
    if not match:
        raise HTTPException(status_code=409, detail="Əvvəl bu vakansiyanı qiymətləndir (POST /vacancies/{id}/score).")
    if match.score < INTERVIEW_MIN_SCORE:
        raise HTTPException(
            status_code=409,
            detail=f"Bal {match.score}-dir. Müsahibə hazırlığı {INTERVIEW_MIN_SCORE}-dən yüksək bal üçündür.",
        )

    saved = db.scalar(select(InterviewPrep).where(InterviewPrep.vacancy_id == vacancy_id))
    if saved and not refresh:
        return InterviewOut(vacancy_id=vacancy_id, title=vacancy.title, score=match.score, questions=saved.questions)

    # Sütun yeni əlavə olunub: köhnə sətirdə asked boşdursa, saxlanmış sualları götürürük.
    asked = (saved.asked or [q["question"] for q in saved.questions]) if saved else []

    cv = latest_cv(db)
    try:
        result = get_interview_chain().invoke(
            {
                "title": vacancy.title,
                "company": vacancy.company or "məlum deyil",
                "skills": ", ".join(vacancy.skills or []),
                "vacancy_text": vacancy.raw_text[:2500],
                "matched": ", ".join(match.matched) or "yoxdur",
                "missing": ", ".join(match.missing) or "yoxdur",
                "cv_text": learned.cv_text_for(db, cv, 2500),
                "asked": "\n".join(f"- {q}" for q in asked) or "none",
            }
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    questions = [q.model_dump() for q in result.questions]
    asked = (asked + [q["question"] for q in questions])[-ASKED_LIMIT:]
    if saved:
        saved.questions, saved.asked = questions, asked
    else:
        db.add(InterviewPrep(vacancy_id=vacancy_id, questions=questions, asked=asked))
    db.commit()
    return InterviewOut(vacancy_id=vacancy_id, title=vacancy.title, score=match.score, questions=questions)


def make_document(db: Session, vacancy_id: int, kind: str, refresh: bool) -> DocumentOut:
    """Vakansiya üçün CV və ya motivasiya məktubu yaradır, bazada saxlayır."""
    vacancy = db.get(Vacancy, vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Vakansiya tapılmadı.")
    match = db.scalar(select(Match).where(Match.vacancy_id == vacancy_id))
    if not match:
        raise HTTPException(status_code=409, detail="Əvvəl bu vakansiyanı qiymətləndir (POST /vacancies/{id}/score).")

    saved = db.scalar(select(Document).where(Document.vacancy_id == vacancy_id, Document.kind == kind))
    if saved and not refresh:
        return DocumentOut(vacancy_id=vacancy_id, kind=kind, language=saved.language, content=saved.content)

    cv = latest_cv(db)
    writer = get_cv_writer() if kind == "cv" else get_letter_writer()
    inputs = {
        "title": vacancy.title,
        "company": vacancy.company or "məlum deyil",
        "skills": ", ".join(vacancy.skills or []),
        "matched": ", ".join(match.matched) or "yoxdur",
        "missing": ", ".join(match.missing) or "yoxdur",
        "vacancy_text": vacancy.raw_text[:3000],
        "cv_text": learned.cv_text_for(db, cv, 6000),
    }
    try:
        result = writer.invoke(inputs)
        # Yoxlama: tərtib olunmuş CV-də "çatmayan" bacarıq olmamalıdır. Varsa, bir dəfə yenidən cəhd edirik.
        if kind == "cv" and find_claimed_missing(result.content, match.missing):
            result = writer.invoke(inputs)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    if kind == "cv":
        claimed = find_claimed_missing(result.content, match.missing)
        if claimed:
            raise HTTPException(
                status_code=422,
                detail=f"Yaradılan CV-də səndə olmayan bacarıq göründü: {', '.join(claimed)}. Təkrar cəhd et.",
            )

    if saved:
        saved.language, saved.content = result.language, result.content
    else:
        db.add(Document(vacancy_id=vacancy_id, kind=kind, language=result.language, content=result.content))
    db.commit()
    return DocumentOut(vacancy_id=vacancy_id, kind=kind, language=result.language, content=result.content)


@app.post("/vacancies/{vacancy_id}/tailored-cv", response_model=DocumentOut)
def tailored_cv(vacancy_id: int, refresh: bool = False, db: Session = Depends(get_db)):
    """CV-ni vakansiyanın dilində və ona uyğun hazırlayır (yalnız real təcrübə, yeni bacarıq əlavə olunmur)."""
    return make_document(db, vacancy_id, "cv", refresh)


@app.post("/vacancies/{vacancy_id}/cover-letter", response_model=DocumentOut)
def cover_letter(vacancy_id: int, refresh: bool = False, db: Session = Depends(get_db)):
    """Vakansiyanın dilində qısa motivasiya məktubu yazır."""
    return make_document(db, vacancy_id, "letter", refresh)


def check_and_save(db: Session, vacancy: Vacancy) -> VacancySuspicionOut:
    try:
        result = check_text(vacancy.raw_text, get_suspicion_chain())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    vacancy.suspicion_level = result["level"]
    vacancy.suspicion_score = result["score"]
    vacancy.suspicion_signals = result["signals"]
    db.commit()
    bump_version()
    return VacancySuspicionOut(vacancy_id=vacancy.id, title=vacancy.title, **result)


@app.post("/check-text", response_model=SuspicionOut)
def check_raw_text(req: CheckTextRequest):
    """Mətni şübhəli əlamətlərə görə yoxlayır, bazaya heç nə yazmır."""
    try:
        return check_text(req.text, get_suspicion_chain())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")


@app.post("/vacancies/{vacancy_id}/check", response_model=VacancySuspicionOut)
def check_vacancy(vacancy_id: int, db: Session = Depends(get_db)):
    """Bazadakı bir vakansiyanı yoxlayır və nəticəni saxlayır."""
    vacancy = db.get(Vacancy, vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Vakansiya tapılmadı.")
    return check_and_save(db, vacancy)


@app.post("/check-all", response_model=list[VacancySuspicionOut])
def check_all(db: Session = Depends(get_db)):
    """Bazadakı bütün vakansiyaları yoxlayır (hər biri üçün bir Gemini çağırışı)."""
    vacancies = db.scalars(select(Vacancy).order_by(Vacancy.id)).all()
    results = [check_and_save(db, v) for v in vacancies]
    return sorted(results, key=lambda r: r.score, reverse=True)


def application_out(application: Application, vacancy: Vacancy) -> ApplicationOut:
    return ApplicationOut(
        id=application.id,
        vacancy_id=vacancy.id,
        title=vacancy.title,
        company=vacancy.company,
        source_url=vacancy.source_url,
        status=application.status,
        note=application.note,
        applied_at=application.applied_at,
        status_changed_at=application.status_changed_at,
        days_in_status=(now() - application.status_changed_at).days,
    )


@app.put("/vacancies/{vacancy_id}/application", response_model=ApplicationOut)
def save_application(vacancy_id: int, req: ApplicationIn, db: Session = Depends(get_db)):
    """Müraciəti qeyd edir və ya statusunu dəyişir."""
    vacancy = db.get(Vacancy, vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Vakansiya tapılmadı.")
    application = set_status(db, vacancy_id, req.status, req.note)
    bump_version()
    return application_out(application, vacancy)


@app.get("/applications", response_model=list[ApplicationOut])
def get_applications(status: ApplicationStatus | None = None, db: Session = Depends(get_db)):
    """Bütün müraciətlər, istəsən yalnız bir status üzrə."""
    return [application_out(a, v) for a, v in list_applications(db, status)]


@app.get("/applications/due-reminders", response_model=list[ApplicationOut])
def get_due_reminders(days: int = REMINDER_DAYS, db: Session = Depends(get_db)):
    """7 gündür cavabsız qalan müraciətlər (sınaq üçün days=0 yaz)."""
    return [application_out(a, v) for a, v in due_reminders(db, days)]


@app.post("/applications/{application_id}/reminded")
def mark_reminded(application_id: int, db: Session = Depends(get_db)):
    """Xatırlatma göndəriləndən sonra çağırılır ki, eyni xatırlatma təkrar getməsin."""
    application = db.get(Application, application_id)
    if not application:
        raise HTTPException(status_code=404, detail="Müraciət tapılmadı.")
    application.reminded_at = now()
    db.commit()
    return {"id": application_id, "reminded": True}


@app.post("/process-new", response_model=ProcessNewOut)
def process_new(request: Request, db: Session = Depends(get_db)):
    """Yeni vakansiyaları yoxlayır və qiymətləndirir. Hazır olanlara toxunmur, ona görə tez-tez çağırmaq olar.

    Paneldən çağırılanda yalnız sənin balların hesablanır, n8n çağıranda CV-si olan hər kəsinki.
    """
    checked, detailed, errors = 0, 0, []

    # Səviyyə, təcrübə və yaş sonradan əlavə olunub: köhnə vakansiyalarda burada bir dəfə doldurulur.
    # Bacarıqlara toxunmuruq, yoxsa hesablanmış bal onlara uyğun gəlməzdi.
    outdated = select(Vacancy).where(Vacancy.extract_version < EXTRACT_VERSION)
    for vacancy in db.scalars(outdated).all():
        try:
            data = get_chain().invoke({"text": vacancy.raw_text})
            for field in ("seniority", "experience_min", "experience_max", "age_min", "age_max"):
                setattr(vacancy, field, getattr(data, field))
            vacancy.extract_version = EXTRACT_VERSION
            db.commit()
            detailed += 1
        except Exception as e:
            db.rollback()
            errors.append(f"Gemini xətası: {str(e)[:200]}")
    if detailed:
        bump_version()

    unchecked = db.scalars(select(Vacancy).where(Vacancy.suspicion_level.is_(None))).all()
    for vacancy in unchecked:
        try:
            check_and_save(db, vacancy)
            checked += 1
        except HTTPException as e:  # biri alınmasa, qalanları davam edir
            db.rollback()
            errors.append(str(e.detail))

    scored = 0
    if request.state.by_n8n:
        for user_id in db.scalars(select(User.id)).all():
            with SessionLocal() as own:
                own.info["user_id"] = user_id
                scored += score_new(own, errors)
    elif db.scalar(select(Cv.id)):
        scored = score_new(db, errors)
    else:
        errors.append("CV yüklənməyib, bal hesablanmadı.")
    return ProcessNewOut(scored=scored, checked=checked, detailed=detailed, errors=errors)


def score_new(db: Session, errors: list[str]) -> int:
    """Sessiyanın istifadəçisi üçün hələ balı olmayan vakansiyaları qiymətləndirir."""
    cv = db.scalar(select(Cv).order_by(Cv.id.desc()))
    if not cv:
        return 0
    if cv.level is None:
        try:
            cv.level = get_level_chain().invoke({"cv_text": cv.text[:6000]}).level
            db.commit()
        except Exception as e:  # səviyyə məcburi deyil: ballar onsuz da hesablanır
            db.rollback()
            errors.append(f"Səviyyə tapılmadı: {str(e)[:200]}")
    scored = 0
    unscored = select(Vacancy).where(Vacancy.id.not_in(select(Match.vacancy_id)))
    for vacancy in db.scalars(unscored).all():
        try:
            score_with_gemini(db, vacancy, cv)
            scored += 1
        except HTTPException as e:
            db.rollback()
            errors.append(str(e.detail))
    return scored


def choose_roles(db: Session, cv: Cv) -> list[dict]:
    """CV-yə uyğun vəzifələri Gemini ilə tapıb CV sətrində saxlayır."""
    try:
        skills = learned.known_skills(db, get_cv_skills(db, cv, get_cv_chain()))
        roles = find_roles(skills, learned.cv_text_for(db, cv, 5000), get_roles_chain())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    cv.roles = roles
    db.commit()
    return roles


@app.get("/roles", response_model=list[RoleOut] | None)
def get_roles(db: Session = Depends(get_db)):
    """CV-yə görə axtarılan vəzifələr. Hələ tapılmayıbsa, null qaytarır."""
    return db.scalar(select(Cv.roles).order_by(Cv.id.desc()))


@app.post("/roles", response_model=list[RoleOut])
def refresh_roles(db: Session = Depends(get_db)):
    """Vəzifələri CV-dən yenidən tapır."""
    return choose_roles(db, latest_cv(db))


@app.put("/roles", response_model=list[RoleOut])
def keep_roles(req: RolesIn, db: Session = Depends(get_db)):
    """Yalnız adı göndərilən vəzifələri saxlayır, istəmədiklərin axtarılmır."""
    cv = latest_cv(db)
    cv.roles = [role for role in cv.roles or [] if role["title"] in req.titles]
    db.commit()
    return cv.roles


def search_words(db: Session) -> set[str]:
    """Sessiyanın istifadəçisi üçün elan adında axtarılan sözlər."""
    cv = latest_cv(db)
    roles = choose_roles(db, cv) if cv.roles is None else cv.roles
    return {word for role in roles for word in role["words"]}


def everyones_words(db: Session) -> tuple[dict[int, set[str]], list[str]]:
    """n8n üçün: CV-si olan hər istifadəçinin axtarış sözləri. Birində xəta olsa, qalanları davam edir."""
    words, errors = {}, []
    for user_id in db.scalars(select(User.id)).all():
        with SessionLocal() as own:
            own.info["user_id"] = user_id
            try:
                if own.scalar(select(Cv.id)):
                    words[user_id] = search_words(own)
            except HTTPException as e:
                errors.append(str(e.detail))
    return words, errors


def save_found(user_id: int, words: set[str]) -> None:
    """Bu dəqiqə saytlarda olan uyğun vakansiyaları istifadəçinin CV-sində qeyd edir."""
    with SessionLocal() as own:
        own.info["user_id"] = user_id
        cv = own.scalar(select(Cv).order_by(Cv.id.desc()))
        if cv:
            cv.found = {"at": now().isoformat(), "ids": online_now(own, words)}
            own.commit()


collect_lock = Lock()


@app.post("/collect", response_model=CollectOut)
def collect_vacancies(
    request: Request, limit: int = Query(MAX_PAGES, ge=1, le=MAX_PAGES), db: Session = Depends(get_db)
):
    """Vakansiya saytlarında CV-yə uyğun yeni elanları axtarır. Balı sonra /process-new hesablayır."""
    if request.state.by_n8n:
        words, errors = everyones_words(db)
    else:
        words, errors = {db.info["user_id"]: search_words(db)}, []
    all_words = set().union(*words.values())
    if not all_words:
        raise HTTPException(status_code=409, detail=errors[0] if errors else "Axtarılan vəzifə yoxdur. Vəzifələri CV-dən yenidən tap.")
    if not collect_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Hazırda başqa axtarış gedir, bir az sonra yoxla.")

    def save(raw_text: str, url: str) -> tuple[int, str, bool]:
        result = save_vacancy(db, raw_text, url, need_skills=True)
        return result.vacancy.id, result.vacancy.title, result.duplicate

    try:
        result = collect(db, all_words, save, limit)
        for user_id, own_words in words.items():
            save_found(user_id, own_words)
        return {**result, "errors": errors + result["errors"]}
    finally:
        collect_lock.release()


@app.get("/found", response_model=FoundOut | None)
def get_found(db: Session = Depends(get_db)):
    """Son internet axtarışının nəticəsi. Hələ axtarılmayıbsa, null qaytarır."""
    return db.scalar(select(Cv.found).order_by(Cv.id.desc()))


@app.get("/alerts", response_model=list[AlertOut])
def get_alerts(min_score: int = ALERT_MIN_SCORE, db: Session = Depends(get_db)):
    """Telegram-a göndəriləcək, hələ göndərilməmiş mesajlar."""
    return pending_alerts(db, min_score)


@app.post("/vacancies/{vacancy_id}/notified")
def mark_notified(vacancy_id: int, db: Session = Depends(get_db)):
    """Xəbərdarlıq göndəriləndən sonra çağırılır ki, eyni vakansiya təkrar getməsin."""
    vacancy = db.get(Vacancy, vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Vakansiya tapılmadı.")
    vacancy.notified_at = now()
    db.commit()
    return {"id": vacancy_id, "notified": True}


@app.post("/learning-plan", response_model=PlanOut)
def create_learning_plan(req: PlanIn, db: Session = Depends(get_db)):
    """Ən faydalı çatmayan bacarıqlar üçün həftəlik plan yaradır. Köhnə planı əvəz edir."""
    cv = latest_cv(db)
    chosen = pick_skills(db, req.weeks)
    if not chosen:
        raise HTTPException(status_code=409, detail="Çatmayan bacarıq tapılmadı. Əvvəl vakansiyaları qiymətləndir.")
    try:
        weeks = make_weeks(chosen, learned.known_skills(db, cv.skills), req.hours_per_week, get_learning_chain())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    db.execute(delete(LearningPlan))
    plan = LearningPlan(hours_per_week=req.hours_per_week, weeks=weeks)
    db.add(plan)
    db.commit()
    return plan


@app.get("/learning-plan", response_model=PlanOut | None)
def get_learning_plan(db: Session = Depends(get_db)):
    """Hazırkı plan. Hələ yaradılmayıbsa, null qaytarır."""
    return db.scalar(select(LearningPlan).order_by(LearningPlan.id.desc()))


def update_task(db: Session, ref: TaskRef, changes: dict) -> LearningPlan:
    """Plandakı bir tapşırığı dəyişir, qalanlarına toxunmur."""
    # with_for_update: iki tapşırıq eyni anda dəyişsə, biri digərini silməsin.
    # populate_existing: plan əvvəl oxunubsa, bazadakı ən son halını götürsün.
    plan = db.get(LearningPlan, ref.plan_id, with_for_update=True, populate_existing=True)
    check_task(plan, ref)
    weeks = deepcopy(plan.weeks)  # yeni obyekt vermirsə, SQLAlchemy dəyişikliyi görmür
    weeks[ref.week]["tasks"][ref.task].update(changes)
    plan.weeks = weeks
    db.commit()
    return plan


def check_task(plan: LearningPlan | None, ref: TaskRef) -> None:
    if not plan or ref.week >= len(plan.weeks) or ref.task >= len(plan.weeks[ref.week]["tasks"]):
        raise HTTPException(status_code=404, detail="Tapşırıq tapılmadı, səhifəni yenilə.")


@app.patch("/learning-plan/task", response_model=PlanOut)
def patch_task(req: TaskPatchIn, db: Session = Depends(get_db)):
    """Tapşırığı "etdim" kimi qeyd edir və ya qeydini yazır."""
    return update_task(db, req, req.model_dump(include={"done", "note"}, exclude_none=True))


@app.post("/learning-plan/lesson", response_model=PlanOut)
def task_lesson(req: LessonIn, db: Session = Depends(get_db)):
    """Tapşırıq üçün dərs yazır. Bir dəfə yazılan dərs saxlanır, Gemini təkrar çağırılmır."""
    plan = db.get(LearningPlan, req.plan_id)
    check_task(plan, req)
    week = plan.weeks[req.week]
    task = week["tasks"][req.task]
    if task.get("lesson") and not req.refresh:
        return plan

    try:
        draft = write_lesson(week, req.task, learned.known_skills(db, latest_cv(db).skills), get_lesson_chain())
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    changes = {"lesson": draft.model_dump(include={"summary", "sections", "mistakes"})}
    if not task.get("links"):  # linklərdən əvvəl yaradılmış köhnə plan
        changes["links"] = make_links([(draft.doc_url, draft.search_query)])[0]
    return update_task(db, req, changes)


def find_chat(db: Session, req: CoachIn) -> tuple[dict, CoachChat | None]:
    key = {
        "plan_id": req.plan_id,
        "mode": req.mode,
        "week": -1 if req.mode == "planner" else req.week,
        "task": req.task if req.mode == "quiz" else -1,
    }
    return key, db.scalar(select(CoachChat).filter_by(**key).execution_options(populate_existing=True))


def coach_out(chat: CoachChat | None) -> CoachOut:
    if not chat:
        return CoachOut(messages=[])
    finished, passed = coach.quiz_state(chat.quiz)
    return CoachOut(messages=chat.messages, finished=finished, passed=passed)


@app.post("/learning-plan/coach", response_model=CoachOut)
def coach_reply(req: CoachIn, db: Session = Depends(get_db)):
    """Köməkçi: yoxlama (quiz), nədən başlamaq (planner), müsahibə cavabı (interview).

    message boşdursa, saxlanmış söhbət qaytarılır, yoxdursa, yenisi başlayır.
    """
    plan = db.get(LearningPlan, req.plan_id)
    check_task(plan, TaskRef(plan_id=req.plan_id, week=req.week or 0, task=req.task or 0))
    key, chat = find_chat(db, req)
    fresh = chat is None or req.restart
    if req.message is None and (req.mode == "planner" or not fresh):
        return coach_out(chat)

    week = plan.weeks[req.week or 0]
    quiz = chat.quiz if chat else None
    seen = len(chat.messages) if chat else 0
    old = [] if fresh else chat.messages
    mine = [coach.user(req.message)] if req.message else []
    if req.mode == "interview" and not any(t["done"] for t in week["tasks"]):
        raise HTTPException(
            status_code=409,
            detail="Bu həftədən hələ heç bir tapşırıq bitməyib. Əvvəl birini et və tik qoy, sonra onun haqqında danışarsan.",
        )
    if req.mode == "quiz" and not fresh and coach.quiz_state(quiz)[0]:
        raise HTTPException(status_code=409, detail="Bu yoxlama bitib. Yenisini başlat.")

    chains = get_coach_chains()
    try:
        if req.mode == "planner":
            new = coach.advise(plan.weeks, plan.hours_per_week, old, req.message, chains["planner"])
        elif req.mode == "interview":
            text = req.message or "Bu bacarıq haqqında cavab hazırla."
            new = coach.interview_answer(week, learned.cv_text_for(db, latest_cv(db), 5000), old, text, chains["interview"])
        elif fresh:
            mine = []  # yoxlama həmişə sualla başlayır
            new, quiz = coach.start_quiz(week, week["tasks"][req.task], quiz["asked"] if quiz else [], chains["quiz"])
        else:
            new, quiz = coach.answer_quiz(week["tasks"][req.task], quiz, req.message, chains["grade"])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")

    # Gemini yazana qədər başqa pəncərədən mesaj gəlibsə, onun üstünə yazmırıq.
    _, chat = find_chat(db, req)
    if (len(chat.messages) if chat else 0) != seen:
        raise HTTPException(status_code=409, detail="Söhbət başqa pəncərədə dəyişib, səhifəni yenilə.")
    if chat is None:
        chat = CoachChat(**key)
        db.add(chat)
    chat.messages, chat.quiz = (old + mine + new)[-60:], quiz
    db.commit()
    return coach_out(chat)


def finished_week(db: Session, ref: WeekRef) -> dict:
    """Bitmiş həftəni qaytarır. Bitməmiş bacarıq CV-yə yazılmır."""
    plan = db.get(LearningPlan, ref.plan_id)
    if not plan or ref.week >= len(plan.weeks):
        raise HTTPException(status_code=404, detail="Həftə tapılmadı, səhifəni yenilə.")
    week = plan.weeks[ref.week]
    if not all(t["done"] for t in week["tasks"]):
        raise HTTPException(status_code=409, detail="Bu həftənin bütün tapşırıqları hələ bitməyib.")
    return week


@app.post("/learning-plan/cv-line", response_model=CvLineOut)
def cv_line(req: WeekRef, db: Session = Depends(get_db)):
    """Öyrənilən bacarıq üçün CV cümləsi təklif edir. Bazaya heç nə yazmır, qərarı istifadəçi verir."""
    week = finished_week(db, req)
    cv = latest_cv(db)
    try:
        line = learned.write_line(week, cv.text, get_cv_line_chain())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    quizzes = db.scalars(
        select(CoachChat).filter_by(plan_id=req.plan_id, mode="quiz", week=req.week)
    ).all()
    checked = sum(1 for q in quizzes if coach.quiz_state(q.quiz)[1])
    return CvLineOut(skill=week["skill"], line=line, tasks=len(week["tasks"]), checked=checked)


@app.get("/learned-skills", response_model=LearnedList)
def get_learned(db: Session = Depends(get_db)):
    cv = db.scalar(select(Cv).order_by(Cv.id.desc()))
    return {
        "learned": learned.learned_rows(db),
        "known": learned.known_skills(db, cv.skills if cv else None),
    }


@app.post("/learned-skills", response_model=LearnedChange)
def add_learned(req: LearnedIn, db: Session = Depends(get_db)):
    """Təsdiqlənmiş cümləni CV-yə əlavə edir. Sonra /process-new çağırılmalıdır ki, ballar yenilənsin."""
    week = finished_week(db, req)
    cv = latest_cv(db)
    skill = week["skill"]
    if db.scalar(select(LearnedSkill).where(LearnedSkill.skill == skill)):
        raise HTTPException(status_code=409, detail=f"{skill} artıq CV-nə əlavə olunub.")
    line = learned.with_skill_name(req.line, skill)
    try:
        embedding = embed(line)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini xətası: {str(e)[:200]}")
    row = LearnedSkill(skill=skill, line=line, embedding=embedding)
    db.add(row)
    db.flush()  # row.id almaq üçün
    learned.add_chunk(db, cv, row)
    rescored = learned.reset_scores(db, Match.missing.any(skill))
    db.commit()
    bump_version()
    return LearnedChange(skill=skill, line=line, rescored=rescored)


@app.delete("/learned-skills/{learned_id}", response_model=LearnedChange)
def remove_learned(learned_id: int, db: Session = Depends(get_db)):
    """Bacarığı CV-dən geri götürür."""
    row = db.get(LearnedSkill, learned_id)
    if not row:
        raise HTTPException(status_code=404, detail="Bacarıq tapılmadı, səhifəni yenilə.")
    learned.remove_chunk(db, row)
    rescored = learned.reset_scores(db, Match.matched.any(row.skill))
    change = LearnedChange(skill=row.skill, line=row.line, rescored=rescored)
    db.delete(row)
    db.commit()
    bump_version()
    return change
