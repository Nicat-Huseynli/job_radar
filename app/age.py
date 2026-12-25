"""Elanın yaş tələbi istifadəçiyə uyğundurmu? Bala təsir etmir, yalnız xəbərdarlıqdır."""
from datetime import date

from sqlalchemy.orm import Session

from app.models import User, Vacancy


def get_birth_year(db: Session) -> int | None:
    user = db.get(User, db.info["user_id"])
    return user.birth_year if user else None


def age_warning(vacancy: Vacancy, birth_year: int | None) -> str | None:
    """Yaş dəqiq uyğun gəlmirsə, xəbərdarlıq mətni qaytarır."""
    if birth_year is None:
        return None
    # Yalnız ili bilirik: ad günü hələ keçməyibsə, yaş 1 az olur. Şübhə varsa, xəbərdarlıq etmirik.
    oldest = date.today().year - birth_year
    youngest = oldest - 1
    low, high = vacancy.age_min, vacancy.age_max
    if low is not None and oldest < low:
        return f"Yaşın az gəlir: ən azı {low} istənilir"
    if high is not None and youngest > high:
        return f"Yaşın çox gəlir: ən çoxu {high} istənilir"
    return None
