"""Vakansiya linkini açır və səhifədən elanın mətnini çıxarır.

Saytın robots.txt faylı səhifəni qadağan edirsə, oxunmur və istifadəçi mətni əllə yapışdırır.
"""
import ipaddress
import json
import re
import socket
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "IsRadari/1.0"
MAX_BYTES = 3_000_000
MAX_CHARS = 15_000
MIN_CHARS = 150  # bundan qısadırsa, səhifədə elan mətni yoxdur
MAX_REDIRECTS = 5

NOISE_TAGS = ["script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside", "form"]
# Bu başlıqdan sonra başqa elanlar gəlir, onların bacarıqları qarışmasın deyə kəsirik.
SIMILAR_JOBS = re.compile(
    r"^\s*(oxşar (vakansiyalar|elanlar)|bənzər (vakansiyalar|elanlar)|bu elanlar da maraqlı ola bilər|digər elanlar|similar (jobs|vacancies)|похожие вакансии)\s*:?\s*$",
    re.IGNORECASE | re.MULTILINE,
)


class PageError(Exception):
    """Səhifəni oxumaq alınmadı; mətni istifadəçiyə göstərilir."""


def check_public(url: str) -> None:
    """Yalnız internetdəki ünvanlara icazə verir: baza, Redis və ev şəbəkəsi linklə açılmasın."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise PageError("Link http:// və ya https:// ilə başlamalıdır.")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, None)}
    except socket.gaierror:
        raise PageError("Bu sayt tapılmadı, linki yoxla.")
    if not all(ipaddress.ip_address(a).is_global for a in addresses):
        raise PageError("Bu ünvan internetdə deyil, oxunmur.")


def download(client: httpx.Client, url: str) -> tuple[httpx.Response, bytes]:
    """Səhifəni yükləyir. Hər yönləndirmədə ünvanı yenidən yoxlayır."""
    for _ in range(MAX_REDIRECTS + 1):
        check_public(url)
        with client.stream("GET", url) as response:
            if response.has_redirect_location:
                url = urljoin(url, response.headers["location"])
                continue
            body = b""
            for part in response.iter_bytes():
                body += part
                if len(body) > MAX_BYTES:
                    raise PageError("Səhifə çox böyükdür.")
            return response, body
    raise PageError("Link çox yönləndirilir.")


def open_client() -> httpx.Client:
    return httpx.Client(timeout=15, headers={"User-Agent": USER_AGENT})


def robots_rules(client: httpx.Client, url: str) -> RobotFileParser:
    """Saytın robots.txt qaydaları. can_fetch ilə səhifəyə icazə yoxlanır."""
    response, body = download(client, urljoin(url, "/robots.txt"))
    rules = RobotFileParser()
    if response.status_code >= 500:
        rules.disallow_all = True  # qaydanı oxuya bilmədiksə, risk etmirik
    elif response.status_code >= 400:
        rules.allow_all = True  # fayl yoxdur, qadağa da yoxdur
    else:
        rules.parse(body.decode("utf-8", "replace").splitlines())
    return rules


def get_html(client: httpx.Client, url: str, rules: RobotFileParser, kind: str = "html") -> bytes:
    """Qaydalar icazə verirsə, səhifəni gətirir."""
    if not rules.can_fetch(USER_AGENT, url):
        raise PageError("Sayt bu səhifəni proqramla oxumağa icazə vermir. Mətni kopyalayıb yapışdır.")
    response, body = download(client, url)
    if response.status_code >= 400:
        raise PageError(f"Sayt səhifəni vermədi ({response.status_code}). Mətni kopyalayıb yapışdır.")
    if kind not in response.headers.get("content-type", ""):
        raise PageError("Link veb səhifə deyil. Mətni kopyalayıb yapışdır.")
    return body


def job_posting(soup: BeautifulSoup) -> dict | None:
    """Bir çox sayt elanı Google üçün JobPosting formasında da yazır. Varsa, ən təmiz mənbə budur."""
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        items = data if isinstance(data, list) else [data]
        items += [x for i in items if isinstance(i, dict) for x in (i.get("@graph") or [])]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting" and item.get("description"):
                return item
    return None


def clean(text: str) -> str:
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def html_to_text(html: bytes | str) -> str:
    """HTML-dən elanın mətnini çıxarır."""
    soup = BeautifulSoup(html, "html.parser")
    title = clean(soup.title.get_text()) if soup.title else ""

    posting = job_posting(soup)
    for tag in soup(NOISE_TAGS):
        tag.decompose()
    body = clean((soup.find("main") or soup.body or soup).get_text("\n"))
    similar = SIMILAR_JOBS.search(body)
    if similar:
        body = body[: similar.start()].strip()

    if posting:
        # Təsvir HTML formasında olur, bəzən işarələri də kodlanmış (&lt;p&gt;) gəlir.
        description = BeautifulSoup(str(posting["description"]), "html.parser").get_text("\n")
        description = clean(BeautifulSoup(description, "html.parser").get_text("\n"))
        if len(description) >= MIN_CHARS:
            company = posting.get("hiringOrganization")
            company = company.get("name") if isinstance(company, dict) else company
            head = [str(posting.get("title") or title), f"Şirkət: {company}" if company else ""]
            body = "\n".join([line for line in head if line] + [description])
            title = ""

    if len(body) < MIN_CHARS:
        raise PageError("Səhifədə elan mətni tapılmadı. Mətni kopyalayıb yapışdır.")
    return "\n".join(line for line in (title, body) if line)[:MAX_CHARS]


def fetch_vacancy_text(url: str) -> str:
    """Linkdən vakansiya mətnini gətirir və ya aydın səbəblə PageError verir."""
    try:
        with open_client() as client:
            return html_to_text(get_html(client, url, robots_rules(client, url)))
    except (httpx.HTTPError, httpx.InvalidURL):
        raise PageError("Sayt cavab vermədi. Bir az sonra yoxla və ya mətni yapışdır.")
