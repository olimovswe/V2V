from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response

from app.api.auth import router as auth_router
from app.api.admin import router as admin_router
from app.api.dub import router as dub_router
from app.core.config import settings
from app.core.bootstrap import bootstrap_admin
from app.core.database import create_schema, dispose_database
from app.api.media import router as media_router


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
app.include_router(dub_router)
app.include_router(admin_router)
app.include_router(media_router)


@app.get("/", include_in_schema=False)
async def serve_frontend() -> FileResponse:
    return FileResponse("app/static/index.html")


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
