"""jobsearch.az saytından yeni elanları özü tapıb gətirir.

Saytı gəzmirik: sayt bütün elan linklərini sitemap.xml faylında özü verir. Oradan uyğun adlı
yeni linkləri seçib hər dəfə bir neçəsini, aralarında fasilə ilə oxuyuruq.
Hər sayt buna icazə vermir. Yeni sayt əlavə etməzdən əvvəl robots.txt və istifadə qaydalarını oxu.
"""
import re
import time
from datetime import date
from html import unescape

import httpx
from bs4 import BeautifulSoup
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SeenLink, Vacancy
from app.page import PageError, get_html, html_to_text, job_posting, open_client, robots_rules

SITEMAP_URL = "https://jobsearch.az/sitemap.xml"
# Linkin sonu: şirkət-vəzifə-nömrə. Nömrə böyükdürsə, elan yenidir.
VACANCY_URL = re.compile(r"https://jobsearch\.az/vacancies/([a-z0-9-]+)-(\d+)")

# Linkdə bunlardan biri varsa, elan oxunur. Öz axtarışına görə dəyiş (ə → e, ş → s, ı → i yazılır).
KEYWORDS = (
    "ai", "ml", "llm", "python", "data", "developer", "backend", "back-end", "software",
    "machine-learning", "suni-intellekt", "proqramlasdirici", "proqramci", "proqram-teminati",
)
MAX_PAGES = 10  # bir dəfəyə ən çoxu neçə elan oxunur
PAUSE_SECONDS = 3  # iki səhifə arasında fasilə, sayta yük olmasın
MAX_TRIES = 3  # açılmayan səhifəyə neçə dəfə cəhd edilir

MONTHS = ("yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avq", "sen", "okt", "noy", "dek")
DEADLINE = re.compile(r"Son tarix\s*:?\s*(\d{1,2})\s+([a-z]{3})[a-z]*\.?\s+(\d{4})", re.IGNORECASE)


def is_relevant(slug: str) -> bool:
    """Söz bütöv uyğun gəlməlidir: 'ai' sözü 'aile' içində tapılmır."""
    return any(f"-{word}-" in f"-{slug}-" for word in KEYWORDS)


def relevant_links(sitemap: str) -> list[str]:
    """Sitemap-dən uyğun elan linkləri, ən yenisi birinci."""
    found = {}
    for url in re.findall(r"<loc>\s*(.*?)\s*</loc>", sitemap):
        match = VACANCY_URL.fullmatch(unescape(url))
        if match and is_relevant(match[1]):
            found[match[0]] = int(match[2])
    return sorted(found, key=found.get, reverse=True)


def deadline_of(html: bytes) -> date | None:
    """Elanın son müraciət tarixi, tapılmasa None."""
    soup = BeautifulSoup(html, "html.parser")
    valid_through = str((job_posting(soup) or {}).get("validThrough") or "")
    try:
        return date.fromisoformat(valid_through[:10])
    except ValueError:
        pass
    match = DEADLINE.search(soup.get_text(" "))
    if not match or match[2].lower() not in MONTHS:
        return None
    try:
        return date(int(match[3]), MONTHS.index(match[2].lower()) + 1, int(match[1]))
    except ValueError:
        return None


def new_links(db: Session, links: list[str]) -> list[str]:
    """Bazada olan, artıq baxılan və dəfələrlə açılmayan linkləri çıxarır."""
    known = set(db.scalars(select(Vacancy.source_url).where(Vacancy.source_url.is_not(None))))
    known |= set(
        db.scalars(select(SeenLink.url).where((SeenLink.status != "açılmadı") | (SeenLink.tries >= MAX_TRIES)))
    )
    return [url for url in links if url not in known]


def remember(db: Session, url: str, status: str) -> None:
    row = db.get(SeenLink, url)
    if row is None:
        row = SeenLink(url=url, tries=0)
        db.add(row)
    row.status = status
    row.tries += 1
    db.commit()


def reason(error: Exception) -> str:
    """Xətanın ilk cümləsi. 'Mətni yapışdır' məsləhəti avtomatik yığıma aid deyil."""
    return str(error).split(". ")[0]


def collect(db: Session, save) -> dict:
    """Yeni elanları oxuyub save(mətn, link) ilə bazaya yazır. save dublikat olanda True qaytarır."""
    result = {"added": [], "duplicates": 0, "expired": 0, "waiting": 0, "errors": []}
    with open_client() as client:
        try:
            rules = robots_rules(client, SITEMAP_URL)
            links = new_links(db, relevant_links(get_html(client, SITEMAP_URL, rules, kind="xml").decode("utf-8", "replace")))
        except (httpx.HTTPError, PageError) as e:
            result["errors"].append(f"Elan siyahısı oxunmadı: {reason(e)}")
            return result

        result["waiting"] = len(links)
        for url in links[:MAX_PAGES]:
            time.sleep(PAUSE_SECONDS)
            try:
                html = get_html(client, url, rules)
                deadline = deadline_of(html)
                if deadline and deadline < date.today():
                    remember(db, url, "vaxtı keçib")
                    result["expired"] += 1
                    result["waiting"] -= 1
                    continue
                text = html_to_text(html)
            except (httpx.HTTPError, PageError) as e:
                remember(db, url, "açılmadı")
                result["errors"].append(f"{url}: {reason(e)}")
                continue
            try:
                title, duplicate = save(text, url)
            except HTTPException as e:  # Gemini cavab vermir: qalanları növbəti yığıma saxlayırıq
                db.rollback()
                remember(db, url, "açılmadı")  # daim xəta verən elan növbəni bağlamasın
                result["errors"].append(str(e.detail))
                break
            remember(db, url, "dublikat" if duplicate else "əlavə olundu")
            result["waiting"] -= 1
            if duplicate:
                result["duplicates"] += 1
            else:
                result["added"].append(title)
    return result
