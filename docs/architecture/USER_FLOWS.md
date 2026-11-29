# User oqimlari va amallari

## 1. Visitor: landing va hisob ochish

1. `GET /` orqali visitor V2V landing, YouTube/MP4 manba formasi, xizmat qadamlarini, limitlarni, FAQ va footer'ni ko'radi. Public sahifada boshqa foydalanuvchilarning private joblari yoki soxta demo videolar ko'rsatilmaydi.
2. Guest header'da `Kirish` va `Bepul boshlash` tugmalari ko'rinadi; ikkalasi bitta login/register sahifasini tegishli tabda ochadi. Video yuborish auth view'ni ochadi. YouTube havolasi auth davomida saqlanadi; upload qilingan faylni login'dan keyin qayta tanlash kerak.
3. Email login `POST /api/v1/auth/login`, email registration `POST /api/v1/auth/register` orqali ishlaydi. Parol kamida 12 belgi. Yangi user header'ida kvota va `Mening videolarim` tugmasi ko'rinadi.
4. Telegram login `/api/v1/auth/telegram/start` orqali Telegram OIDC authorization-code + PKCE oqimini boshlaydi. So'rovda BotFather Client ID va alohida numeric `bot_id` yuboriladi; scope faqat `openid profile`. Server state, nonce va verifier'ni qisqa muddatli HttpOnly cookie'da saqlaydi; callback state/nonce va Telegram ID token signature, issuer, audience, expiry'ni tekshiradi. Mavjud Telegram ID account'ga kiradi, yangi ID email talab qilmasdan `user` roli va 10 daqiqa kvota bilan yaratiladi.
5. Server JWT `HttpOnly` cookie va CSRF cookie beradi. Email va Telegram registration'da role'ni server `user` qiladi; frontend role tanlay olmaydi.
6. Login yoki validation xatosi auth form ostida ko'rsatiladi; muvaffaqiyatli login'da oq-qizil workspace, qolgan kvota va shaxsiy video history ko'rinadi.
7. Logout CSRF bilan `POST /logout`; browser cookies o'chiriladi, user landing ko'rinishiga qaytadi. Token server-side revoke qilinmaydi.

Email verification, password recovery, MFA va account deletion yo'q. Email account va Telegram account avtomatik birlashtirilmaydi; Telegram login uchun BotFather'dan Client ID/Secret, bot ID va ruxsat etilgan callback URL kerak. Bot API tokeni foydalanuvchidan so'ralmaydi va bot orqali DM jo'natilmaydi.

## 2. Authenticated user: dublyaj

```mermaid
sequenceDiagram
  actor U as User
  participant UI as Browser UI
  participant API as FastAPI
  participant DB as SQL DB
  participant P as Pipeline
  U->>UI: YouTube URL yoki MP4 + voice + resolution
  UI->>API: POST /dub/jobs yoki /dub/uploads + CSRF
  API->>DB: Video/job create, commit
  API-->>UI: 202 queued + job id
  API->>P: BackgroundTasks
  UI->>API: SSE + 2.5s polling
  P->>DB: Quota reserve / progress / final state
  P->>P: yt-dlp/upload, Gemini, FFmpeg, MP4 + HLS VOD
  API-->>UI: Status/progress
  UI->>API: Protected HLS playlist/segment GET
```

1. User YouTube URL yoki MP4 fayl, 6 voice preset va 720p/1080p tanlab submit qiladi. Job formasi sahifaning boshida; owner-scoped job gallery esa workflow izohlaridan keyin ko'rsatiladi.
2. API YouTube uchun HTTPS host/11-char ID tekshiradi; upload uchun `video/mp4`, MP4 signature, 1 GB default byte cap va ffprobe duration (15 min max) tekshiradi. Job row yaratadi.
3. Pipeline audio'ni 20 sec chunks'ga ajratadi, Gemini STT/translation/TTS, FFmpeg align/concat/mux va HLS VOD package qiladi. Chunk API xatosida 3 marta exponential backoff bilan qayta urinadi.
4. Pipeline cache hit bo'lmasa duration'ga teng soniyada quota reserve qiladi; failure'da qaytaradi. Cache hit quota olmaydi.
5. UI SSE + fallback polling orqali job statusini ko'rsatadi. Ready bo'lgach same-origin protected HLS player va MP4 download link chiqadi. HLS.js CDN bo'lmasa yoki qo'llanmasa MP4 playback fallback ishlaydi; error bo'lsa redacted message chiqadi.
6. History faqat o'zining so'nggi 50 job'ini gallery ko'rinishida ko'rsatadi. Har kartada haqiqiy status, davomiylik, progress va tayyor job uchun download link bor; public marketing preview yoki boshqa account ma'lumoti ishlatilmaydi. Refresh button loading/empty/error holatiga ega. Cancel/edit/delete yo'q.

## 3. Admin journey

Admin bootstrap credentials bilan login qiladi → Admin tab ochadi → summary cards va Jobs/Users/Audit log tabs'ni ko'radi. Failed job'da confirm qilib retry qiladi; user quota qo'shish uchun seconds va reason kiritadi. Permission server'da yana tekshiriladi va mutation audit log'ga yoziladi.

## 4. UX holatlari va cheklovlar

| Holat | UI xulqi |
|---|---|
| Default | Visitor uchun public landing, header'da `Kirish` / `Bepul boshlash`; birlashtirilgan auth view'da email formalar va Telegram tugmasi. |
| Loading | Auth submit disabled/status text; job progress; history va admin list loading message. |
| Empty | Job history va admin table empty-state. |
| Error | Role/API/network/job error `role=alert` yoki status region'da; provider stack/path ko'rsatilmaydi. |
| Unauthorized | `/auth/me` 401 bo'lsa public landing saqlanadi; auth CTA login/register'ni ochadi. Admin route'da 403 admin error; ownership mismatch 404. |
| Offline/restart | SSE reconnect qilmaydi, polling davom etadi. Server restart'da stored job state qoladi, ammo background task to'xtagan bo'lishi mumkin; manual refresh mavjud. |
| Result | Protected HLS VOD player + protected MP4 download; HLS only after full batch completion. Result path same-origin `/api/v1/dub/jobs/...` bo'lishi shart. |

Account quota UI auth response'da va job tugagach yangilanadi. Gemini key bo'lmasa dubbing bajarilmaydi; xato UI'da ko'rsatiladi.
