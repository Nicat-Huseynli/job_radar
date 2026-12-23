import os
from functools import lru_cache

from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.models import EMBED_DIM


@lru_cache
def get_embedder() -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(
        model=os.environ.get("EMBEDDING_MODEL", "gemini-embedding-001"),
        output_dimensionality=EMBED_DIM,
    )   


def vacancy_text(title: str, company: str | None, skills: list[str], raw_text: str) -> str:
    """Embedding üçün mətn: əsas sahələr + vakansiya mətninin əvvəli."""
    head = f"{title}. {company or ''}. Skills: {', '.join(skills)}."
    return f"{head}\n{raw_text[:1500]}"


def embed(text: str) -> list[float]:
    return get_embedder().embed_documents([text])[0]


def embed_many(texts: list[str], batch_size: int = 50) -> list[list[float]]:
    """Çox mətni partiyalarla vektora çevirir (hər sorğuda ən çox batch_size mətn)."""
    vectors: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        vectors.extend(get_embedder().embed_documents(texts[i : i + batch_size]))
    return vectors


def embed_question(text: str) -> list[float]:
    """Sualı vektora çevirir (axtarış üçün)."""
    return get_embedder().embed_query(text)
