"""Tapşırıqların altındakı öyrənmə linkləri.

Gemini link uydura bilər, ona görə hər sənəd linkini kod açıb yoxlayır. Açılmayan link
göstərilmir, yerinə Google axtarışı qoyulur. YouTube üçün də axtarış linki verilir:
Gemini konkret videonun ünvanını dəqiq bilmir, axtarış isə həmişə işləyir.
"""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus, urlsplit

import httpx
from bs4 import BeautifulSoup

from app.page import USER_AGENT, PageError, clean, download

NOT_FOUND = re.compile(r"\b404\b|not found|page doesn.t exist", re.IGNORECASE)


def page_title(client: httpx.Client, url: str) -> str | None:
    """Link işləyirsə, səhifənin əsl başlığını qaytarır, işləmirsə None."""
    try:
        response, body = download(client, url)
    except (PageError, httpx.HTTPError, httpx.InvalidURL, ValueError):
        return None
    if response.status_code != 200 or "html" not in response.headers.get("content-type", ""):
        return None
    # Köhnə səhifə silinəndə saytlar çox vaxt ana səhifəyə yönləndirir: bu da işləməyən linkdir.
    if urlsplit(url).path.strip("/") and not urlsplit(str(response.url)).path.strip("/"):
        return None
    soup = BeautifulSoup(body, "html.parser")
    title = " ".join(clean(soup.title.get_text()).split()) if soup.title else ""
    if not title or NOT_FOUND.search(title):
        return None
    return title[:90]


def make_links(items: list[tuple[str, str]]) -> list[list[dict]]:
    """Hər (sənəd linki, axtarış sözləri) cütü üçün iki link: oxumaq və baxmaq."""
    with httpx.Client(timeout=8, headers={"User-Agent": USER_AGENT}) as client:
        with ThreadPoolExecutor(8) as pool:  # yoxlamalar eyni anda gedir ki, gözləmə uzanmasın
            titles = list(pool.map(lambda item: page_title(client, item[0]) if item[0] else None, items))

    result = []
    for (url, query), title in zip(items, titles):
        words = quote_plus(query)
        read = (
            {"kind": "doc", "title": title, "url": url}
            if title
            else {"kind": "search", "title": f"Google-da axtar: {query}", "url": f"https://www.google.com/search?q={words}"}
        )
        video = {"kind": "video", "title": f"YouTube-da bax: {query}", "url": f"https://www.youtube.com/results?search_query={words}"}
        result.append([read, video])
    return result
