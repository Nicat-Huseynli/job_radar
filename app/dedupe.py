import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Vacancy

# Cosine məsafəsi bu həddən kiçikdirsə, iki vakansiyanı eyni sayırıq.
DUPLICATE_DISTANCE = float(os.environ.get("DUPLICATE_DISTANCE", "0.05"))


def find_duplicate(db: Session, source_url: str | None, embedding: list[float]) -> Vacancy | None:
    """Dublikat filtri: əvvəl link eynidirsə, sonra məzmun çox oxşardırsa."""
    if source_url:
        same_link = db.scalar(select(Vacancy).where(Vacancy.source_url == source_url))
        if same_link:
            return same_link

    distance = Vacancy.embedding.cosine_distance(embedding)
    row = db.execute(
        select(Vacancy, distance.label("distance"))
        .where(Vacancy.embedding.is_not(None))
        .order_by(distance)
        .limit(1)
    ).first()
    if row and row.distance < DUPLICATE_DISTANCE:
        return row.Vacancy
    return None
