# V2V arxitektura hujjatlari

Hujjatlar V2V repository'sidagi amaldagi kodga moslashtirilgan. **Implemented** — joriy kodda bor; **incomplete** — ishlaydigan qismi bor, lekin production/mahsulot talabining hammasi bajarilmagan; **planned/proposed** — hali kodda yo'q.

## Hujjatlar

1. [Tizim arxitekturasi](./SYSTEM_ARCHITECTURE.md) — stack, komponentlar, data flow, DB va API.
2. [Admin panel](./ADMIN_PANEL.md) — ishlaydigan admin ekranlari/API, amallar va cheklovlar.
3. [Rollar va ruxsatlar](./ROLES_AND_PERMISSIONS.md) — code'dagi `user`/`admin`, permission matrix va resource scope.
4. [User oqimlari](./USER_FLOWS.md) — register/login, dubbing, history va admin journey'lari.
5. [Design system](./DESIGN_SYSTEM.md) — mavjud Tailwind UI va accessibility holati.
6. [Deployment va xavfsizlik](./DEPLOYMENT_AND_SECURITY.md) — local setup, migrations, tests, secrets va production risklari.
7. [Gaplar va qarorlar](./DOCUMENTATION_GAPS.md) — real implementatsiya chegaralari, xavflar va ochiq product/engineering savollari.

## Tezkor holat

V2V YouTube yoki MP4 manbasidan o'zbekcha dublyaj HLS VOD/MP4 tayyorlaydigan FastAPI ilovasi. Account register/login, JWT cookie auth, role checks, SQLAlchemy persistence, Alembic migration, owner-scoped job/media, 20 sec chunks, bepul kvota, audit qilinadigan admin quota adjustment va failed-job retry mavjud. Bitta responsive HTML sahifada user workspace va role-gated admin bo'limlari berilgan.

Bu **ishlaydigan MVP slice**, production-ready yoki 10,000 foydalanuvchini isbotlagan tizim emas: HLS faqat butun batch tugagach tayyor, background queue/cache process-local, Redis ishlatilmaydi, rate limiting yo'q, retention/cleanup va monitoring/backups sozlanmagan. Gemini end-to-end dubbing uchun haqiqiy `GEMINI_API_KEY`, YouTube internet access hamda `yt-dlp`/FFmpeg kerak.

## Manba ustuvorligi

- Runtime xulq: `app/` va `migrations/` kodi.
- Setup: [README.md](../../README.md), `.env.example`, `requirements.txt`, `alembic.ini`.
- `docs/design-doc.md` — intended product direction; joriy feature'larning dalili emas.
- OsonSlayd faqat hujjatlarning chuqurligi/tuzilishi uchun reference bo'lgan; uning product rules yoki stack'i ko'chirilmagan.
