# Tizim arxitekturasi

## 1. Mahsulot va feature holati

V2V YouTube yoki user yuklagan MP4 videodagi nutqni o'zbekchaga tarjima qilib, dublyajlangan HLS VOD va MP4 beradi.

| Holat | Imkoniyat |
|---|---|
| Implemented | Email registration/login/logout; Telegram OIDC login/registration when configured; user/admin role; 10 daqiqalik initial quota; YouTube va MP4 job; owner-scoped history/status/SSE/media; HLS VOD package + MP4 download; browser-compatible H.264 output; 20-second audio chunks; automatic dominant-voice matching; 720p/1080p; admin dashboard/analytics, user search/detail, credit/role/status controls, job retry, audit and dependency health. |
| Incomplete | Background work FastAPI `BackgroundTasks`'da; HLS faqat butun video batch tayyorlangandan keyin yaratiladi, first-frame SLO bajarilmaydi. Timestamp/speaker annotations olinadi, lekin speaker bo'yicha translation/TTS alignment qo'llanmaydi. Gemini key va real media binaries talab qiladi. |
| Unsupported | Redis rate limiting/distributed lock/queue, payment/revenue/referral, email verification/password reset, user impersonation/delete, arbitrary SQL console, share/collaboration, comments, notifications, DB/object-storage backup automation. |

Automatic voice mode classifies the dominant vocal presentation in the first audio chunk and selects the matching male/female TTS preset; ambiguous classification keeps the default voice. H.264/yuv420p inputs are copied, while other video codecs are converted to H.264 for browser compatibility. Source duration is shown as `m:ss`; YouTube metadata remains authoritative, so a link resolving to a shorter clip is not extended.

## 2. Stack, components, relationships

| Layer | Joriy ishlatilishi |
|---|---|
| Frontend | `app/static/index.html`, HTML + Tailwind CDN + vanilla JS; FastAPI root route'dan bir origin'da serve qilinadi. |
| API | FastAPI async route'lar `app/api/`; Pydantic v2 request/response `app/models/schemas.py`. |
| Database | SQLAlchemy 2 async engine/session; local SQLite default, PostgreSQL+asyncpg URL qo'llab-quvvatlanadi; Alembic migrations. |
| Authentication | Email/password uchun Argon2 + PyJWT HS256; Telegram OIDC authorization-code + PKCE, server-side token exchange/JWKS validation; HttpOnly access cookie va alohida readable CSRF cookie. Bearer token ham qabul qilinadi. |
| Media pipeline | `yt-dlp` yoki bounded local MP4 upload, FFmpeg/ffprobe, Gemini Interactions STT/TTS + text translation, 20-second audio chunks, local MP4 + HLS VOD. |
| Background | FastAPI `BackgroundTasks`; Redis `REDIS_URL` config'da bor, ammo Redis client/queue yo'q. |
| Storage/cache | `temp_media/` local filesystem (upload default limit 1 GB); output job UUID orqali owner/admin-protected MP4, HLS playlist va segment routes; process-local variant cache. |

```mermaid
flowchart LR
  Browser["Browser: static HTML/JS"] --> API["FastAPI"]
  API --> Auth["Auth + CSRF dependencies"]
  Auth --> DB["SQLAlchemy async DB"]
  API --> Jobs["Owner-scoped job routes"]
  Jobs --> DB
  Jobs --> BG["BackgroundTasks"]
  BG --> Pipe["Dubbing pipeline"]
  Pipe --> YT["yt-dlp + FFmpeg"]
  Pipe --> Gemini["Gemini API"]
  Pipe --> Local["temp_media/ local disk"]
  API --> Media["Auth + ownership-protected media route"]
  Media --> Local
  Admin["Admin routes/UI"] --> DB
  Config[".env settings"] -. "configured, not connected" .-> Redis["Redis"]
```

## 3. Authentication va lifecycle

1. `POST /api/v1/auth/register` email'ni normalize qiladi, Argon2 hash saqlaydi, role'ni `user` qilib qo'yadi, access/CSRF cookie beradi. Parol 12–128 belgi.
2. `POST /login` credential tekshiradi; disabled account 403 oladi.
3. Telegram auth configured bo'lsa `/telegram/start` random state/nonce va PKCE verifier yaratib, Telegram OIDC'ga redirect qiladi. Callback cookie'dagi state'ni tekshiradi, code'ni serverda almashtiradi va JWKS orqali ID token signature, issuer, audience, expiry, nonce'ni tekshiradi. `telegram_user_id` topilsa mavjud account ishlatiladi; bo'lmasa email/password'siz `user` account va boshlang'ich quota yaratiladi.
4. Email va Telegram login muvaffaqiyatida bir xil `v2v_access` JWT (default 60 min), `HttpOnly`, `SameSite=Lax` cookie va readable CSRF cookie beriladi; production'da access cookie `Secure`. Cookie-based state mutation `X-CSRF-Token` bilan tekshiriladi. Authorization Bearer token ishlatilsa CSRF check o'tkazib yuboriladi.
5. Har authenticated request user'ni DB'dan qayta topadi; user role va `is_active` shu yerdan olinadi. Logout cookie'larni o'chiradi, lekin JWT server-side revoke qilinmaydi va expiry tugaguncha o'g'irlangan token ishlashi mumkin.
6. Admin bootstrap faqat `BOOTSTRAP_ADMIN_EMAIL/PASSWORD` bilan first admin yaratadi. Email oddiy user'ga tegishli bo'lsa startup xato beradi; avtomatik role elevation qilmaydi.

YouTube job create: auth + CSRF → `Video` canonical YouTube ID bo'yicha get-or-create → `DubJob(queued)` commit → background task. Upload route raw MP4 body'ni size-limited temp file'ga oqizadi, MP4 signature/ffprobe duration'ni tekshiradi, SHA-256 bo'yicha video'ni identifikatsiya qiladi, so'ng job yaratadi. Pipeline cache hit bo'lmasa duration bo'yicha kvotani atomik reserve qiladi; audio extract/chunk → Gemini transcription/translation/TTS → align/concat/mux → HLS VOD packaging → ready. Pipeline failure'da quota qaytariladi. Process o'chsa queue task yo'qolishi mumkin.

Admin credit buxgalteriyasi `free_seconds_left` ustunidan foydalanadi: 1 coin = 60 dubbing soniyasi, pul yoki payment ledger emas. Admin dashboarddagi AI cost ham job-level estimate; provider invoice yoki token-level usage sifatida qaralmaydi. Admin status/role/credit o'zgarishlari sabab va `AdminAuditLog` bilan bajariladi.

## 4. Database entities

| Entity | Muhim ustunlar/constraint |
|---|---|
| `User` | UUID; nullable unique email/password hash (email/password yoki Telegram login usullaridan biri); unique nullable `telegram_user_id`, optional username; `free_seconds_left >= 0`, role, active state, created time. Email va Telegram identity avtomatik link qilinmaydi. |
| `Video` | Unique `(source_type, external_id)`, duration, status, output/HLS metadata. |
| `DubJob` | User/video FK, target language, voice, resolution, status/progress, output path/URL, estimated cost, error, `charged_seconds`, `quota_refunded`; `(user_id, created_at)` index. |
| `VideoChunk` | Video FK, chunk index/time range/status; unique `(video_id, chunk_index)`. Hozirgi pipeline bu jadvalga yozmaydi. |
| `AdminAuditLog` | Actor FK (`RESTRICT`), action/resource/reason/details/time; quota o'zgarishi va retry log qilinadi. |

Model va foreign key'lar `app/models/db.py`; boshlang'ich migration `migrations/versions/0001_initial_application_schema.py`. Runtime'da schema auto-create faqat development/test'da; production migration operator tomonidan bajariladi.

## 5. API endpoints va permission

| Method / path | Kirish sharti | Vazifa |
|---|---|---|
| `GET /` | Ochiq | User/admin static app. |
| `GET /health` | Ochiq | Process liveness, DB/provider health emas. |
| `POST /api/v1/auth/register`, `/login` | Ochiq | Account yaratish/session olish. |
| `GET /api/v1/auth/providers` | Ochiq | Telegram login sozlangan/sozlanmagan holatini qaytarish. |
| `GET /api/v1/auth/telegram/start`, `/callback` | Ochiq, state + PKCE tekshiruvi | Telegram OIDC login/registration callback. |
| `POST /api/v1/auth/logout` | CSRF | Browser session cookies'ni o'chirish. |
| `GET /api/v1/auth/me` | User/admin | Joriy user va kvota. |
| `GET /api/v1/dub/voices` | Ochiq | Voice presets. |
| `POST /api/v1/dub/jobs` | User/admin + CSRF | Job yaratish (`202`). |
| `POST /api/v1/dub/uploads` | User/admin + CSRF | `video/mp4` raw request body upload, default 1 GB cap (`202`). |
| `GET /api/v1/dub/jobs` | User/admin | Faqat o'z job'lari; pagination. |
| `GET /api/v1/dub/jobs/{id}`, `/stream` | Owner yoki admin | Status/SSE; begona user'ga 404. |
| `GET /api/v1/dub/jobs/{id}/media` | Owner yoki admin | Ready MP4 FileResponse, protected. |
| `GET /api/v1/dub/jobs/{id}/playlist.m3u8`, `/{segment}.ts` | Owner yoki admin | Ready HLS VOD playlist/segment, protected. |
| `GET /api/v1/admin/overview`, `/jobs`, `/users`, `/audit` | Admin | Aggregate/list views, limit/offset. |
| `POST /api/v1/admin/users/{id}/quota` | Admin + CSRF | Sabab bilan quota oshirish va audit. |
| `POST /api/v1/admin/jobs/{id}/retry` | Admin + CSRF | Faqat failed job'ni qayta queue qilish va audit. |

Error'lar hozir FastAPI `detail` formatida. Paginated list'larda `limit` max 100, offset bor; umumiy pagination metadata yo'q.

## 6. Media, cache, logs, scale

- URL faqat HTTPS YouTube host'lari, 443/default port va 11-char video ID bo'lishi kerak. `yt-dlp` metadata/download serverda ishlaydi; download size/timeout va egress firewall hali qo'shilmagan.
- Audio 20 sec chunks, har chunk'da 3 retry (exponential backoff), max parallel `max_concurrent_chunks`; final MP4 va HLS VOD local `temp_media/public`'ga yoziladi. HLS response faqat job ready bo'lgach mavjud; upload/source/intermediate retention/cleanup yo'q.
- Cache key `(source_type, external_id, target_lang, voice, resolution)`; cache process-local. Har user o'z job route'i orqali natijaga kiradi, ammo cache storage shared/process-global emas.
- Logs: Python logger failure type'ni log qiladi, raw provider exception user'ga berilmaydi. Structured logs, request/job correlation, metrics, tracing, audit retention yo'q.
- DB persistence restart'dan omon qoladi; background task va cache yo'qoladi. Redis/Celery/worker cluster yo'q, horizontal scaling yoki 10k load tested emas.
- Backup/restore, object storage, CDN, disk quota/cleanup va cost alertlar tasdiqlanmagan.

## 7. Muhim source tree

| Path | Mas'uliyat |
|---|---|
| `app/main.py` | lifespan, CORS, router registration, root/health. |
| `app/api/auth.py`, `dub.py`, `admin.py`, `media.py` | HTTP endpoints. |
| `app/core/config.py`, `database.py`, `security.py`, `bootstrap.py` | Settings, DB sessions, auth, admin bootstrap. |
| `app/models/db.py`, `schemas.py` | ORM entities/API contracts. |
| `app/services/pipeline.py`, `media.py`, `gemini_dubbing.py`, `telegram_auth.py`, `ffmpeg_locator.py` | Dubbing orchestration, Telegram OIDC, provider/media tooling. |
| `app/static/index.html` | User workspace + admin UI. |
| `migrations/`, `tests/`, `docs/architecture/` | Alembic, automated checks, architecture docs. |
