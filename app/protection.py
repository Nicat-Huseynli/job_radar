"""Bütün cavablara aid brauzer qorumaları."""
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",  # panel başqa saytın içində gizli açıla bilməz
    "Referrer-Policy": "no-referrer",
}
# Panel yalnız öz faylları ilə işləyir: kənardan və ya vakansiya mətnindən gələn kod icra olunmur.
PANEL_CSP = "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"


def protect(app: FastAPI) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Başqa sayt sənin adından sorğu göndərə bilməsin (CSRF).
        origin = request.headers.get("origin")
        if (
            request.method not in ("GET", "HEAD", "OPTIONS")
            and origin
            and urlsplit(origin).netloc != request.headers.get("host")
        ):
            return JSONResponse({"detail": "Sorğu başqa saytdan gəlib."}, status_code=403)

        response = await call_next(request)
        response.headers.update(HEADERS)
        if request.url.path == "/":
            response.headers["Content-Security-Policy"] = PANEL_CSP
        elif not request.url.path.startswith("/static"):
            # Çıxışdan sonra "Geri" düyməsi ilə şəxsi məlumat görünməsin.
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_: Request, error: RequestValidationError):
        # FastAPI adətən göndərilən dəyəri cavabda təkrarlayır, bu isə parol ola bilər. Onu çıxarırıq.
        errors = [{k: e[k] for k in ("type", "loc", "msg")} for e in error.errors()]
        return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)
