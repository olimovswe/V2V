# Implementatsiya gaps va qarorlar

## 1. Intended architecture va implementation

| Masala | Koddagi holat | Ta'sir / keyingi qaror |
|---|---|---|
| Incremental streaming | Runtime 20 sec audio chunk, retry va HLS VOD bor; HLS faqat butun video tayyorlangandan keyin mux qilinadi. | `<12s` first-frame va chunk-by-chunk SSE playback bajarilmaydi. |
| HLS vs MP4 | Har job MP4 source output + HLS VOD playlist/segment local diskda yaratiladi. | Object storage/CDN va disk retention/cleanup yo'q. |
| Transcription pipeline | Interactions STT word timestamps/speaker annotations so'raydi; tarjima butun transcript bo'yicha, TTS bitta voice bilan chunk bo'yicha. | Speaker diarization asosida split/voice mapping/timing alignment ishlatilmaydi. |
| Upload scope | Raw MP4 stream upload, 1 GB default limit, signature, ffprobe duration 15 min max. | Reverse proxy/request ingress size cap, upload retention va object storage belgilanmagan. |
| Queue scalability | DB job record persistence bor; `BackgroundTasks` process memory'da ishlaydi. | Restart'da queued job to'xtashi, multi-instance worker coordination yo'qligi. |
| Redis/cache | `REDIS_URL` config'da bor, Redis client yo'q; cache process-local. | Multi-worker cache/locking/rate limiting yo'q. |
| Resolution | YouTube download selector 720p/1080p limitiga qaraydi; MP4 upload source resolution'ni o'zgartirmaydi. | UI tanlovi output transcode yoki input quality cap bo'lishi aniqlashtirilsin. |
| Admin scope | Overview, jobs, users, audit; quota add va failed retry write action'lari. | Search/filter/detail/suspend/cancel/export/settings/billing yo'q. |
| Role model | `user`, `admin`; `visitor` DB role emas. | Support/superadmin/permission granularity kerakmi, qaror qilish. |
| Frontend | Single HTML/JS Tailwind CDN. | CSP/static asset build, client error telemetry va browser regression suite yo'q. |

## 2. Production blocker va risk

1. `GEMINI_API_KEY` bo'lmasa end-to-end dubbing tasdiqlanmagan; provider model identifiers/account entitlement/pricing haqiqiy account'da tekshirilsin.
2. Redis queue/worker, crash recovery, idempotency, job leases, worker concurrency va rate limiting zarur.
3. Production PostgreSQL provisioning, pool limits, migration rollback, backup + restore drill mavjud emas.
4. Media retention/delete, size/time constraints, local disk exhaustion handling, private video/access consent hal qilinmagan.
5. JWT revocation/refresh, MFA, email verification/password recovery va login abuse guard yo'q.
6. Monitoring/alerts, request correlation, provider usage/cost accounting, load testing yo'q. 10k scale target validated capacity emas.
7. Quota initial free seconds + reserve/refund + admin add bilan cheklangan; paid plan/payment ledger/billing yo'q.
8. AWS screenshot kontekst bo'lgan, ammo AWS resource o'zgartirilmagan; deploy target/IP/instance noma'lum.

## 3. Ochiq product/engineering qarorlari

- Account signup'da email verification/MFA kerakmi?
- 10 minut free quota muddatsizmi yoki period-based; cache hit quota'ni bepul qoldirish kerakmi?
- Output original background audio'ni saqlaydimi? Max output resolution/codec/quality acceptance nima?
- First-frame `<12s` va true progressive HLS streaming production launch uchun hard SLOmi?
- Upload uchun 1 GB local default limit, retention va source deletion siyosati to'g'rimi?
- YouTube private/unlisted URL va copyrighted content uchun qanday qoidalar kerak? User consent/source attribution talab qilinadimi?
- Media/source/intermediate files qancha saqlanadi, user deletion/export request qanday bajariladi?
- Production cloud, DB/Redis hosting, region, domain/CORS, budget, RPO/RTO qanday?
- Support role yoki multi-admin approval kerakmi? Admin role'ni qaysi operational process beradi?

## 4. Evidence paths

- API/auth/admin: `app/api/auth.py`, `app/api/dub.py`, `app/api/admin.py`, `app/api/media.py`.
- Security/config/database: `app/core/security.py`, `app/core/config.py`, `app/core/database.py`, `app/core/bootstrap.py`.
- Pipeline/schema/UI: `app/services/pipeline.py`, `app/models/db.py`, `app/models/schemas.py`, `app/static/index.html`.
- Migration/tests/setup: `migrations/versions/0001_initial_application_schema.py`, `tests/`, `README.md`, `.env.example`.
- Product intention: `docs/design-doc.md`; implementation status yuqorida runtime code'dan olingan, design-doc'dagi rejalardan emas.
