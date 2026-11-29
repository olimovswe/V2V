# V2V — O'zbekcha video dublyaj

V2V YouTube videosi yoki MP4 faylni o'zbek tiliga dublyaj qiladi. Joriy MVP: account yaratish/login, bepul daqiqa kvotasi, job status/progress, user job history, avtomatik manba ovoziga mos TTS, HLS/MP4 playback va role-checked admin sahifasi. AI media pipeline Gemini API kaliti bilan ishlaydi; local development UI va auth uchun kalit shart emas.

## Local development

Python 3.12 tavsiya qilinadi. Lokal default SQLite; production'da `DATABASE_URL`'ni PostgreSQL+asyncpg manziliga almashtir.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

Ilova `http://127.0.0.1:8000` manzilida ochiladi. Testlar:

```bash
python -m pytest -q
```

`ffmpeg` va `ffprobe` executable'lari PATH'da bo'lishi, YouTube download uchun `yt-dlp` install bo'lishi kerak. `GEMINI_API_KEY` kiritilmasa, login, dashboard, admin, health va API schema ishlaydi; dubbing job esa generic xato bilan `failed` bo'ladi. Gemini pipeline'ni ishlatishdan oldin kalitni sozla.

## Birinchi admin

`.env`ga bir martalik `BOOTSTRAP_ADMIN_EMAIL` va `BOOTSTRAP_ADMIN_PASSWORD` berib serverni ishga tushir. Bootstrap email hali mavjud bo'lmasa admin yaratiladi. U oddiy user'ga tegishli bo'lsa startup xato beradi; role'ni avtomatik ko'tarmaydi. Admin yaratilgach bu qiymatlarni olib tashlash tavsiya qilinadi. Oddiy registration orqali admin role berilmaydi.
Admin session bilan `/admin` URL'iga bevosita kirish mumkin; login bo'lmagan foydalanuvchidan login so'raladi, oddiy user admin API ruxsatini olmaydi.

`SECRET_KEY` kamida 32 random belgidan iborat bo'lishi kerak; production'da default dev secret qabul qilinmaydi. Hech qachon real credentials'ni repository'ga yozma.

## Telegram login

Email/parol orqali kirish va ro'yxatdan o'tish doim ishlaydi. Telegram orqali login/ro'yxatdan o'tish uchun BotFather'da V2V botini tanlab Login/OIDC sozlamasida web origin va `TELEGRAM_REDIRECT_URI` callback manzilini ruxsat etilgan URL sifatida qo'sh. `.env`da `TELEGRAM_CLIENT_ID`, `TELEGRAM_CLIENT_SECRET`, `TELEGRAM_BOT_ID` va `TELEGRAM_REDIRECT_URI` kerak; `TELEGRAM_BOT_ID` — BotFather bergan bot tokenining `:` dan oldingi raqamli qismi, tokenning o'zini hech qayerga yuborma. Login faqat `openid profile` scope'larini so'raydi: Bot API tokeni va botdan DM yuborish ruxsati talab qilinmaydi. Telegram-only akkauntga yangi 10 daqiqalik kvota beriladi va foydalanuvchi `telegram_user_id` bilan aniqlanadi; mavjud email akkaunt avtomatik birlashtirilmaydi.

## Admin panel

Bootstrap admin bilan kirgach workspace'dagi **Admin** tugmasi orqali dashboard, foydalanuvchilar, dubbing joblari, AI xarajatlari, audit tarixi va tizim salomatligini ko'rish mumkin. Admin user detail'dan coin-kvotani qo'shishi/ayirishi, rolni almashtirishi va account'ni bloklashi/faollashtirishi mumkin; har bir muhim amal sabab talab qiladi va audit log'ga yoziladi.

Bu loyihada `1 coin = 1 daqiqa = 60 soniya dubbing quota`; coin pul yoki payment balansi emas. AI xarajatlari ham job estimate, real provider billing emas. Payment/referral/paket boshqaruvi, user impersonation va SQL console joriy qilinmagan. Batafsil: [Admin panel](docs/architecture/ADMIN_PANEL.md) va [Rollar va ruxsatlar](docs/architecture/ROLES_AND_PERMISSIONS.md).

## Migrations va konfiguratsiya

Schema:

```bash
python -m alembic upgrade head
```

Muhim environment variables `.env.example`'da: `DATABASE_URL`, `REDIS_URL`, `GEMINI_API_KEY`, `SECRET_KEY`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`, `TELEGRAM_CLIENT_ID`, `TELEGRAM_CLIENT_SECRET`, `TELEGRAM_BOT_ID`, `TELEGRAM_REDIRECT_URI`, `ENVIRONMENT`, `MAX_UPLOAD_SIZE_BYTES`. Hozirgi job background work FastAPI `BackgroundTasks`'da; Redis/Celery durable queue hali joriy qilinmagan.

API docs: `http://127.0.0.1:8000/docs`. Health: `GET /health`.

## Hozirgi cheklovlar

- YouTube va MP4 upload manbalari qo'llanadi; upload default 1 GB va video 15 daqiqagacha.
- Pipeline 20 soniya audio chunk'laridan foydalanadi, avtomatik ovoz rejimida birinchi audio chunk'dagi dominant ovoz taqdimotini aniqlaydi, mos TTS ovozini tanlaydi va HLS VOD/MP4 yaratadi. Brauzerga mos bo'lmagan video codec'lar H.264'ga o'tkaziladi; player MP4 fallback, `object-fit: contain` va fullscreen boshqaruviga ega. Hozircha chunklar user'ga video tayyor bo'lishidan oldin uzatilmaydi.
- Job state SQL DB'da saqlanadi, lekin worker/restart recovery uchun durable task queue yo'q.
- Redis distributed rate limiting/locking, payment, email verification, password reset va production deployment sozlanmagan.
- `docs/architecture/` ichidagi arxitektura hujjatlari implemented, incomplete va proposed qismlarni alohida belgilaydi.
