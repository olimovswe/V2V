# Deployment va xavfsizlik

## Local setup

Python 3.12+, `ffmpeg`, `ffprobe`, internet access va YouTube uchun `yt-dlp` access kerak. [README.md](../../README.md) setup command'larini beradi:

```bash
python -m pip install -r requirements.txt
cp .env.example .env
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
python -m pytest -q
```

`GEMINI_API_KEY` bo'sh bo'lsa login/admin UI ishlaydi, AI dubbing bajarilmaydi. PostgreSQL URL ishlatish mumkin, ammo production DB server/hosting hozircha tekshirilmagan.

## Environment variables

| Variable | Ishlatilishi |
|---|---|
| `DATABASE_URL` | Async SQLAlchemy URL; default local SQLite. |
| `SECRET_KEY` | JWT signing; production'da default dev key taqiqlanadi, kamida 32 belgi kerak. |
| `ENVIRONMENT` | `development`, `test`, `production`; development/test schema auto-create qiladi. |
| `GEMINI_API_KEY` | Gemini dubbing provider credential. |
| `REDIS_URL` | Config'da bor, ammo Redis connection/queue ishlatilmaydi. |
| `MAX_UPLOAD_SIZE_BYTES` | Raw MP4 upload cap; default 1,000,000,000 bytes. |
| `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` | Juft qilib sozlanadi; admin bo'lmasa yaratadi. Email oddiy account'ga tegishli bo'lsa startup fail; credentials account yaratilgach unset qilinadi. |
| `TELEGRAM_CLIENT_ID`, `TELEGRAM_CLIENT_SECRET`, `TELEGRAM_BOT_ID`, `TELEGRAM_REDIRECT_URI` | BotFather Login/OIDC credential, numeric Bot API ID va aniq callback URL. Bot ID faqat raqamdan iborat; Bot API tokeni talab qilinmaydi. |

Telegram login uchun V2V'ga tegishli botni BotFather Login/OIDC sozlamasida domen/callback bilan ruxsat et. Callback URI `/api/v1/auth/telegram/callback`-ga route qilinishi va `TELEGRAM_REDIRECT_URI`-ga byte-for-byte mos bo'lishi kerak. `TELEGRAM_BOT_ID` Bot API tokenining `:` dan oldingi numeric qismi; tokenning o'zini saqlama yoki ulashma. Server authorization-code + PKCE, HttpOnly state cookie, nonce, Telegram JWKS signature, issuer/audience/expiry validation ishlatadi va faqat `openid profile` scope so'raydi. Phone number va botga DM yuborish ruxsati so'ralmaydi. Telegram ID account'ni email account'ga avtomatik ulash mavjud emas.

`.env`'ni Git'ga commit qilma. Real API/cloud credentials'ni source, docs, screenshot yoki log'ga yozma.

## Migration/test/deployment status

- `python -m alembic upgrade head` SQLite migration bilan tekshiriladi; production schema auto-create qilinmaydi.
- `python -m pytest -q`, `python -m compileall -q app migrations tests` project validation command'lari.
- CI, Docker/Compose, production host, HTTPS proxy/domain, process manager, release/rollback, PostgreSQL backup/restore runbook bo'yicha dalil yo'q.
- AWS resource o'zgartirilmagan va deploy qilinmagan.

## Implemented security controls

- Argon2 password hash ishlatiladi; plaintext password saqlanmaydi.
- JWT `HttpOnly`, production'da `Secure`, `SameSite=Lax` access cookie; auth check DB'dagi active state va role'ni tekshiradi.
- Telegram OIDC access token serverda HTTPS orqali olinadi; ID token Telegram JWKS bilan tekshiriladi. Email/parolsiz Telegram account `telegram_user_id` bilan saqlanadi; login uchun alohida email/password credential yaratilmaydi.
- Cookie mutation route'lari double-submit CSRF tekshiradi. Browser UI same-origin.
- YouTube HTTPS host/port/ID allowlist; Pydantic field constraint; DB ORM queries.
- MP4 upload raw body stream bilan yoziladi; byte limit, MP4 `ftyp` signature va ffprobe duration check bor; filename user input'dan olinmaydi.
- Job detail/SSE/media'da owner/admin authorization bor; boshqa user job'i 404 qaytaradi.
- Media FileResponse path DB'da saqlanadi, auth va owner check'dan keyin uzatiladi.
- SQLAlchemy FK/unique/check constraints; quota reservation/refund transaction; admin coin/role/status/retry audit; coin adjustment maps to dubbing seconds, not money.
- API user-facing pipeline error'larida provider stack/path ko'rsatilmaydi.

## Xavf va tekshirilmagan qism

| Area | Hozirgi holat |
|---|---|
| Rate limiting/abuse | Login/register/job creation rate limit yo'q; provider cost/resource abuse himoyasi yetishmaydi. |
| Distributed work | BackgroundTasks restart'ga chidamsiz; worker queue/lease/cleanup/retry policy yo'q. |
| JWT revocation | Logout client cookie'ni o'chiradi; server token'ni revoke qilmaydi. MFA/password reset/email verification yo'q. |
| SSRF/resource limits | Host allowlist bor, ammo DNS/redirect egress policy, download byte/time limit, subprocess timeout, private/unlisted video policy tekshirilmagan. |
| XSS/CDN | Dynamic HTML qiymatlari escape qilinadi; Tailwind CDN script ishlaydi, CSP/SRI sozlanmagan. Browser security test o'tkazilmagan. |
| CSRF/CORS | CORS faqat localhost origin allowlist; production frontend origin config orqali sozlanmaydi. Bearer auth CSRF'ni bypass qiladi. |
| Quota correctness | Cache hit bepul; quota reservation duration bo'yicha; admin coin adjustment audit'lanadi. Coin 60 soniyaga teng; payment/billing ledger va concurrent production load test yo'q. |
| Storage/privacy | Local fayllar retention/secure deletion/backup'siz; process-local global cache. User consent/legal policy tekshirilmagan. |
| HLS delivery | Playlist/segment routes owner/admin check qiladi; package final mux'dan keyin local diskda yaratiladi, CDN/object storage yoki first-frame latency yo'q. |
| Logging/monitoring | Python logger va admin audit bor; aggregation, metrics, tracing, alert, audit immutability/retention yo'q. |
| Database | SQLite development; production PostgreSQL concurrency/backup/migration upgrade test tasdiqlanmagan. |

`GET /health` faqat liveness; dependency readiness sifatida qaralmaydi. Pen-test yoki production certification o'tkazilmagan.
