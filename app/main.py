from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi import Request
from fastapi.responses import RedirectResponse
from starlette import status

from app.api.auth import router as auth_router
from app.api.google_oauth import router as google_auth_router
from app.api.admin import router as admin_router
from app.api.dub import router as dub_router
from app.core.config import settings
from app.core.bootstrap import bootstrap_admin
from app.core.database import create_schema, dispose_database
from app.api.media import router as media_router
from app.api.google_oauth import google_callback


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.environment in {"development", "test"}:
        await create_schema()
    await bootstrap_admin()
    yield
    await dispose_database()


app = FastAPI(title=settings.app_name, version="0.3.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
)

media_dir = Path("temp_media")
media_dir.mkdir(parents=True, exist_ok=True)
app.include_router(auth_router)
app.include_router(google_auth_router)
app.include_router(dub_router)
app.include_router(admin_router)
app.include_router(media_router)


@app.get("/", include_in_schema=False)
async def serve_frontend() -> FileResponse:
    return FileResponse("app/static/index.html")


@app.post("/", include_in_schema=False)
async def google_oauth_form_post(request: Request) -> RedirectResponse:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/x-www-form-urlencoded":
        return await google_callback(request, {})
    try:
        content_length = int(request.headers.get("content-length", "0"))
    except ValueError:
        return await google_callback(request, {})
    if content_length > 8192:
        return await google_callback(request, {})
    body = await request.body()
    if len(body) > 8192:
        return await google_callback(request, {})
    form = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    values = {key: items[0] for key, items in form.items() if items}
    return await google_callback(request, values)


@app.get("/admin", include_in_schema=False)
async def serve_admin_frontend() -> FileResponse:
    return FileResponse("app/static/index.html", headers={"X-Robots-Tag": "noindex, nofollow"})


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}

@app.get("/robots.txt", include_in_schema=False)
async def robots_txt() -> PlainTextResponse:
    return PlainTextResponse(
        "User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api/\nDisallow: /docs\nDisallow: /redoc\nDisallow: /openapi.json\n"
        "Sitemap: https://v2v.best/sitemap.xml\n"
    )


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml() -> Response:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://v2v.best/</loc><changefreq>weekly</changefreq><priority>1.0</priority></url>
</urlset>
"""
    return Response(xml, media_type="application/xml")
