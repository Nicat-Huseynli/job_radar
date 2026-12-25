"""CV-yə uyğun elanları vakansiya saytlarında axtarır.

Saytları gəzmirik: hər sayt bütün elan linklərini sitemap faylında özü verir. Oradan CV-yə görə
tapılmış vəzifələrə (roles.py) uyğun linkləri seçib, yalnız yenilərini fasilə ilə oxuyuruq.
Hər sayt buna icazə vermir. Yeni sayt əlavə etməzdən əvvəl robots.txt və istifadə qaydalarını oxu.
"""
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html import unescape
from itertools import chain, zip_longest
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SeenLink, Vacancy
from app.page import PageError, get_html, html_to_text, job_posting, open_client, robots_rules
from app.roles import matches_words


@dataclass(frozen=True)
class Site:
    name: str
    sitemap: str
    link: re.Pattern  # vakansiya linki, birinci qrup vəzifənin adıdır


SITES = (
    Site("jobsearch.az", "https://jobsearch.az/sitemap.xml", re.compile(r"https://jobsearch\.az/vacancies/([a-z0-9-]+)-\d+")),
    # Burada xəbərlər və tədbirlər də var, vakansiyanı linkindəki sözdən tanıyırıq.
    Site("edumap.az", "https://edumap.az/posts-sitemap.xml", re.compile(r"https://edumap\.az/([a-z0-9-]*(?:vakansiya|axtarilir)[a-z0-9-]*)")),
    Site("smartjob.az", "https://smartjob.az/sitemaps/jobs/1", re.compile(r"https://smartjob\.az/vakansiyalar/([a-z0-9-]+)-[a-z0-9]+")),
)

MAX_PAGES = 10  # bir dəfəyə ən çoxu neçə elan oxunur
MAX_AGE_DAYS = 30  # saytda bundan çox dəyişməyən elan böyük ehtimalla bağlanıb
PAUSE_SECONDS = 3  # eyni saytın iki səhifəsi arasında fasilə, sayta yük olmasın
MAX_TRIES = 3  # açılmayan səhifəyə neçə dəfə cəhd edilir
SITEMAP_MINUTES = 10  # elan siyahısı bu müddətdə təkrar yüklənmir

MONTHS = ("yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avq", "sen", "okt", "noy", "dek")
DEADLINE = re.compile(r"Son tarix\s*:?\s*(\d{1,2})\s+([a-z]{3})[a-z]*\.?\s+(\d{4})", re.IGNORECASE)


@dataclass(frozen=True)
class Link:
    url: str
    name: str  # linkdəki vəzifə adı
    order: tuple  # böyükdürsə, elan yenidir


# Saytın ünvanı → (yüklənmə vaxtı, robots.txt qaydaları, elan linkləri)
_sitemaps: dict[str, tuple[float, RobotFileParser, list[Link]]] = {}


def read_sitemap(site: Site, text: str) -> list[Link]:
    """Sitemap-dəki vakansiya linkləri, ən yenisi birinci. Çoxdan dəyişməyənlər çıxarılır."""
    oldest = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)
    links = {}
    for block in re.findall(r"<url>(.*?)</url>", text, re.DOTALL):
        url = re.search(r"<loc>\s*(.*?)\s*</loc>", block)
        match = site.link.fullmatch(unescape(url[1])) if url else None
        if not match:
            continue
        changed = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block)
        try:
            changed_at = datetime.fromisoformat(changed[1]) if changed else None
        except ValueError:
            changed_at = None
        if changed_at and changed_at.tzinfo is None:
            changed_at = changed_at.replace(tzinfo=timezone.utc)
        if changed_at and changed_at < oldest:
            continue
        number = re.search(r"-(\d+)$", match[0])  # tarix yoxdursa, elanın nömrəsinə baxırıq
        order = (changed_at.timestamp() if changed_at else 0, int(number[1]) if number else 0)
        links[match[0]] = Link(match[0], match[1], order)
    return sorted(links.values(), key=lambda link: link.order, reverse=True)


def load_site(client: httpx.Client, site: Site) -> tuple[RobotFileParser, list[Link]]:
    saved = _sitemaps.get(site.name)
    if saved and time.monotonic() - saved[0] < SITEMAP_MINUTES * 60:
        return saved[1], saved[2]
    rules = robots_rules(client, site.sitemap)
    text = get_html(client, site.sitemap, rules, kind="xml").decode("utf-8", "replace")
    links = read_sitemap(site, text)
    if not links:
        raise PageError("Elan linkləri tapılmadı, saytın quruluşu dəyişib.")
    _sitemaps[site.name] = (time.monotonic(), rules, links)
    return rules, links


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


def remember(db: Session, url: str, status: str, vacancy_id: int | None = None) -> None:
    row = db.get(SeenLink, url)
    if row is None:
        row = SeenLink(url=url, tries=0)
        db.add(row)
    row.status, row.vacancy_id = status, vacancy_id
    row.tries += 1
    db.commit()


def reason(error: Exception) -> str:
    """Xətanın ilk cümləsi. 'Mətni yapışdır' məsləhəti avtomatik axtarışa aid deyil."""
    return str(error).split(". ")[0]


def online_now(db: Session, words: set[str]) -> list[int]:
    """Son yüklənən siyahılara görə hazırda saytlarda olan uyğun elanların bazadakı nömrələri."""
    urls = {link.url for _, _, links in _sitemaps.values() for link in links if matches_words(link.name, words)}
    ids = set(db.scalars(select(Vacancy.id).where(Vacancy.source_url.in_(urls))))
    ids |= set(db.scalars(select(SeenLink.vacancy_id).where(SeenLink.url.in_(urls), SeenLink.vacancy_id.is_not(None))))
    return sorted(ids)


def collect(db: Session, words: set[str], save, limit: int = MAX_PAGES) -> dict:
    """words-ə uyğun yeni elanları oxuyub save(mətn, link) ilə bazaya yazır. save (id, ad, dublikat) qaytarır."""
    result = {"added": [], "read": 0, "duplicates": 0, "expired": 0, "unclear": 0, "waiting": 0, "errors": []}
    with open_client() as client:
        rules, by_site = {}, []
        for site in SITES:
            try:
                rules[urlsplit(site.sitemap).hostname], links = load_site(client, site)
            except (httpx.HTTPError, PageError) as e:  # biri açılmasa, qalan saytlarda axtarırıq
                result["errors"].append(f"{site.name}: {reason(e)}")
                continue
            by_site.append(new_links(db, [link.url for link in links if matches_words(link.name, words)]))

        # Saytlardan növbə ilə götürürük ki, birinin çoxlu elanı o birilərini sıxışdırmasın.
        queue = [url for url in chain.from_iterable(zip_longest(*by_site)) if url]
        failed = set(db.scalars(select(SeenLink.url).where(SeenLink.url.in_(queue))))
        queue.sort(key=lambda url: url in failed)  # əvvəl açılmayanlar axırda yoxlanır
        result["waiting"] = len(queue)
        last_visit = {}
        for url in queue[:limit]:
            host = urlsplit(url).hostname
            time.sleep(max(0, last_visit.get(host, 0) + PAUSE_SECONDS - time.monotonic()))
            result["read"] += 1
            try:
                html = get_html(client, url, rules[host])
                deadline = deadline_of(html)
                text = "" if deadline and deadline < date.today() else html_to_text(html)
            except (httpx.HTTPError, PageError) as e:
                remember(db, url, "açılmadı")
                result["errors"].append(f"{url}: {reason(e)}")
                continue
            finally:
                last_visit[host] = time.monotonic()
            result["waiting"] -= 1
            if not text:
                remember(db, url, "vaxtı keçib")
                result["expired"] += 1
                continue
            try:
                vacancy_id, title, duplicate = save(text, url)
            except PageError:
                remember(db, url, "tələb yoxdur")
                result["unclear"] += 1
                continue
            except HTTPException as e:  # Gemini cavab vermir: qalanları növbəti axtarışa saxlayırıq
                db.rollback()
                remember(db, url, "açılmadı")  # daim xəta verən elan növbəni bağlamasın
                result["waiting"] += 1
                result["errors"].append(str(e.detail))
                break
            remember(db, url, "dublikat" if duplicate else "əlavə olundu", vacancy_id)
            if duplicate:
                result["duplicates"] += 1
            else:
                result["added"].append(title)
    return result
