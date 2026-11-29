# Rollar va ruxsatlar

## Code'da mavjud rollar

- `user`: email yoki configured Telegram registration default role; faqat o'z job/history/media'ga kira oladi.
- `admin`: bootstrap orqali beriladi; global jobs/users/audit/analytics/system status'ni ko'radi, failed job retry qiladi, user coin-kvotasini boshqaradi, account status va `user`/`admin` rolini o'zgartiradi.
- `visitor`: DB role emas; login qilmagan requester sifatida public endpoints'ga kiradi.
- Support/superadmin kabi boshqa role'lar implementatsiya qilinmagan.

## Permission matrix

| Amal | Visitor | User | Admin |
|---|---:|---:|---:|
| UI, health, voice preset ko'rish | Ha | Ha | Ha |
| Register/login | Ha; email yoki Telegram (credential sozlanganida) | Email yoki Telegram identity | Email yoki Telegram identity |
| Dubbing job yaratish | Yo'q | Ha, o'z nomidan | Ha, o'z nomidan |
| Job list/status/SSE/media | Yo'q | Faqat own resource | Barcha jobs |
| Job edit/cancel/delete | Yo'q | Yo'q | Yo'q |
| Admin dashboard, users, jobs, audit, health | Yo'q (401) | Yo'q (403) | Ha |
| Coin-kvota qo'shish/ayirish | Yo'q | Yo'q | Ha; 1 coin = 60 dubbing soniyasi, reason + audit |
| User'ni bloklash/faollashtirish | Yo'q | Yo'q | Ha; self-block va oxirgi faol admin guard |
| User rolini `user`/`admin` qilish | Yo'q | Yo'q | Ha; self-demotion va oxirgi faol admin guard |
| Failed job retry | Yo'q | Yo'q | Ha, confirm + audit |
| Publish/approve/share | N/A | N/A | N/A |
| Gemini credential qiymatini ko'rish/o'zgartirish | Yo'q | Yo'q | Yo'q; faqat configured flag ko'rsatiladi |
| Password reset / user impersonation / delete | Yo'q | Yo'q | Implement qilinmagan |

## Enforcement va data scope

- `get_current_user` JWT'ni tekshiradi va DB'dan faol user'ni topadi.
- `require_admin` server-side `role == "admin"` tekshiradi; UI tab yashirish authorization control emas.
- User API query/filter user ID bilan cheklanadi; `get`, SSE va media'da owner bo'lmagan, admin bo'lmagan request 404 oladi (resource mavjudligini yashiradi).
- Admin API barcha data'ni faqat admin'ga ko'rsatadi. Admin media route orqali barcha job'ga file access bor.
- Admin status mutation `User.is_active`ni yangilaydi; keyingi request'da `get_current_user` bloklangan user'ni 401 bilan rad etadi. O'zini bloklash, o'z rolini pasaytirish va oxirgi faol adminni bloklash/demotion serverda rad etiladi.
- Job, quota, output resource ownership user'ga tegishli; canonical `Video` va cache shared bo'lishi mumkin, ammo API job record ownership tekshiradi.
- State-changing cookie-auth route'lar (job create, logout, admin quota/retry) CSRF cookie/header double-submit juftligini tekshiradi. Bearer token qo'llanadi va CSRF bypass qiladi; token'ni private client'da saqlash qoidasi alohida yo'q.
- Unauthorized 401, insufficient role 403, boshqa user'ning job'i 404. FastAPI validation error 422; quota yetishmasa job failed bo'lib message qaytaradi.

## Xavfsizlik/audit chegaralari

Coin-kvota qo'shish/ayirish, rol/status o'zgarishi va retry audit'ga yoziladi; retry sababi hozircha generic, quota adjustment operator sababini talab qiladi. `1 coin = 60 sec` faqat dubbing quota konversiyasi, pul/billing modeli emas. JWT logout server-side revoke emas. Rate limiting, login throttling, email verification, password reset, admin step-up/MFA, support scope, permission granularity va audit retention hozircha yo'q.

Telegram login'da email yoki telefon scope so'ralmaydi; faqat `openid profile` ishlatiladi. Yangi Telegram account `telegram_user_id` bilan aniqlanadi; mavjud email account'ga avtomatik link qilinmaydi. Telegram Client ID/Secret, numeric Bot ID va BotFather'da ruxsat etilgan callback URL bo'lmasa provider UI'da disabled turadi. Bot API tokeni talab qilinmaydi.

Mahsulotda publish/approval concept, team/organization access yo'q; shuning uchun matrix'da ataylab yo'q.
