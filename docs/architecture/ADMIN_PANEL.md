# Admin panel

## Holat va navigation

Admin interface `app/static/index.html` ichidagi role-gated workspace; haqiqiy authorization backend dependency bilan bajariladi. Users/jobs jadvalidagi hisob ustuni email yoki Telegram username ko'rsatadi. UI navigation permission o'rnini bosa olmaydi.

| Sahifa/tab | Ko'rsatadigan ma'lumot | UI action | Holat |
|---|---|---|---|
| Umumiy | User/active/blocked, job statuslari, tayyor video daqiqalari, taxminiy AI cost; 7 kunlik user/job chart va ro'yxatdan natijagacha funnel | Yangilash | Implemented; billing daromadi yoki payment metrikasi emas. |
| Foydalanuvchilar | Email/Telegram/ID qidirish, role/status filter, pagination, ro'yxatdan o'tgan vaqt, coin-kvota | Detail ochish | Implemented. |
| User detail | Job jami/ready/failed, account state, rol va quota | Coin qo'shish/ayirish, user/admin rolini almashtirish, bloklash/faollashtirish | Implemented; sabab majburiy, CSRF, audit, self-lockout/last-admin guard. |
| Dublyaj joblari | Owner, YouTube ID, holat/progress, video davomiyligi, taxminiy AI cost, sana/xato | Qidirish, holat filteri, failed job retry | Implemented; cancel/delete va video preview yo'q. |
| AI xarajatlari | Joblardan hisoblangan taxminiy provider cost, tayyor daqiqalar, oxirgi 30 kun job hajmi | Refresh | Implemented; token-level telemetry va to'lov daromadi mavjud emas. |
| Audit tarixi | Admin action, resource, actor, sabab va vaqt | Sahifalash | Implemented; filter/export/retention va DB-level immutability yo'q. |
| Salomatlik | DB connectivity, FFmpeg/FFprobe mavjudligi, Gemini key configured flag, in-process job runner ogohlantirishi | Refresh | Implemented; Gemini credential real API probe qilinmaydi va secret UI'ga chiqarilmaydi. |
| To'lov, referral, paketlar, SQL console, kontent shablonlari | V2V'da tegishli payment/referral/schema yo'q yoki OsonSlayd'ga xos | — | Ataylab implement qilinmagan; arbitrary SQL, impersonation va maxfiy kalit tahriri xavfli. |

## Endpoint contract

| Endpoint | Action / guard |
|---|---|
| `GET /api/v1/admin/overview` | Admin-only aggregate count. |
| `GET /api/v1/admin/analytics?days=7..90` | Admin-only kunlik ro'yxatdan o'tish va job counts. |
| `GET /api/v1/admin/system` | Admin-only readiness indicator; secret qiymatlarini qaytarmaydi. |
| `GET /api/v1/admin/jobs?status=&q=&limit=&offset=` | Admin-only paginated job listing; status allowlist; owner/video search. |
| `GET /api/v1/admin/users?q=&role=&state=&limit=&offset=` | Admin-only paginated user search/filter. |
| `GET /api/v1/admin/users/{id}` | Admin-only user detail + job summary. |
| `POST /api/v1/admin/users/{id}/quota` | Admin + CSRF; 1–100,000 sec, 5–500 char reason; transactionda quota va audit yozuvi. |
| `POST /api/v1/admin/users/{id}/credits` | Admin + CSRF; 1 coin = 60 dubbing soniyasi; add/subtract, balans manfiy yoki 100,000 sec'dan katta bo'lmaydi; audit yozuvi. Coin pul/billing balansi emas. |
| `PATCH /api/v1/admin/users/{id}/status` | Admin + CSRF; bloklash/faollashtirish, sabab va audit; self-block va oxirgi faol adminni bloklash rad etiladi. |
| `PATCH /api/v1/admin/users/{id}/role` | Admin + CSRF; faqat `user`/`admin`; sabab va audit; self-demotion va oxirgi faol admin demotion rad etiladi. |
| `POST /api/v1/admin/jobs/{id}/retry` | Admin + CSRF; faqat `failed`, job state reset qilinib background task boshlanadi; audit yozuvi. |
| `GET /api/v1/admin/audit` | Admin-only read-only, limit/offset. |

## States, safeguards, gaps

- Overview/list'da loading, empty, API error; user/job list'da qidiruv, filter va sahifalash mavjud.
- Coin operation'da 1 coin = 60 sec (`free_seconds_left`); u alohida pul, paid credit, payment transaction yoki revenue emas.
- Job retry browser confirm talab qiladi, server status'ni qayta tekshiradi. Quota/coin/role/status o'zgarishlari sabab oladi; barcha mutationlar CSRF va `require_admin` bilan himoyalangan.
- UI faqat `role=admin` bo'lganda tab ko'rsatadi; API har request'da role tekshiradi. Non-admin direct API request 403 oladi.
- Audit log append-only application insert sifatida qo'llanadi; alohida DB immutability, export yoki retention kafolati yo'q.
- Admin role bootstrap env bilan yaratiladi. Last-active-admin/self-lockout guard bor; step-up auth/MFA va dual-control yo'q.
- Password reset, admin sifatida user nomidan kirish, user delete, payment/referral/paket boshqaruvi, export, private-content preview va arbitrary SQL console mavjud emas.

AI xarajat metrikasi `DubJob.estimated_cost_usd` yig'indisi bo'lib, invoice/token darajasidagi haqiqiy Gemini billing emas. Queue depth `queued_jobs` count bilan cheklangan; latency, cache hit, storage va API traffic metrikalari yozilmaydi.
