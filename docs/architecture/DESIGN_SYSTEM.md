# Design system

## Kuzatilgan joriy UI

UI bitta `app/static/index.html` faylida vanilla JavaScript va Tailwind CSS CDN bilan tuzilgan. Alohida token/config library yoki bundled custom font yo'q; fontlar system sans fallback'dan olinadi. Ommaviy landing va login sahifasi turli rang mavzularida; autentifikatsiyadan keyingi user ish maydoni landing bilan bir xil oq-qizil mavzuga o'tadi.

| Tushuncha | Ommaviy va user landing | Login/register | Admin panel |
|---|---|---|---|---|
| Canvas | Oq (`#fff`), qora matn (`#111318`) | Slate dark theme | Oq (`#fff`) |
| Accent | Qizil (`#ed1c24`), asosiy CTA qora | Indigo (`bg-indigo-600`) | Qizil accent; admin amallari mavjud API bilan ishlaydi |
| Card | Oq, och kulrang border (`#e6e8ed`), yumshoq shadow, rounded | Slate card (`bg-slate-900`, `border-slate-800`) | Oq kartalar, och border |
| Typography | System sans; markaziy hero, muted gray izohlar | Tailwind/browser sans; heading `text-2xl/3xl` | Tailwind/browser sans; tablitsa va boshqaruv shakllari |
| Layout | Hero formasi, fact strip, capability cards, 4 qadamli jarayon, FAQ va footer | Oq/light auth card; login va register tablari, email formalar, Telegram provider tugmasi | Admin hostida email/parol login oynasi; role `admin` bo'lsa boshqaruv jadvallari |
| Controls | YouTube/MP4 source tabs, URL/file input, ovoz va sifat tanlovi | Dark input/select, label va focus ring | Admin tabs, quota form va failed-job retry |
| Navigation | V2V waveform mark; Imkoniyatlar/Jarayon/Savollar; `Kirish` va `Bepul boshlash` | V2V brand/back link; login/register tabs | `admin.v2v.best` da faqat admin kirishi va chiqish |
| Status/data | Limitlar konfiguratsiyadagi V2V faktlari; public demo/count yo'q | Auth status/error states | Owner-scoped job gallery, progress, output link, audit summary |

Subtitr va video tahlili landing'da disabled holatda. Telegram login OIDC tugmasi config yo'q bo'lsa disabled ko'rinadi; public auth screen'da email login/register mavjud, `admin.v2v.best` da esa register va provider tugmalari yashirilib, bitta email/parol login qoladi. Admin hostida `role=admin` bo'lmagan sessiya user panelga o'tmaydi. Stats qatori real sozlamalarga asoslangan limitlarni ko'rsatadi (15 daqiqa video, 10 daqiqa default kvota, ikki manba), ommaviy foydalanuvchi/job sonini uydirmaydi. User gallery faqat autentifikatsiyadan keyingi `/api/v1/dub/jobs` javobidan olinadi; public sahifada boshqa foydalanuvchilarning private videolari yoki namuna media ko'rsatilmaydi.

Desktop header sticky. `max-width: 680px` da nav havolalari va bepul kvota pill yashiriladi, cards/steps mos ravishda ustunlarga o'tadi; `max-width: 420px` da gallery va footer bir ustun bo'ladi. 390 px viewport'da logged-out va simulyatsiya qilingan user holatlarida horizontal overflow tekshirildi.

## Holatlar va accessibility

Login/register tab `role=tab`; landing manba tablarida `tabpanel`, `aria-selected`, roving `tabindex` va chap/o'ng arrow-key navigation bor. Form fields label'ga ega; job progress `role=progressbar`/`aria-valuenow`; error `role=alert`; loading `role=status`; keyboard ishlatadigan native controls va focus ring mavjud. Gallery empty/loading/error holatlari bor, job status matn bilan beriladi. Status faqat rang bilan berilmaydi. Admin table kichik ekranlarda horizontal scroll qiladi.

WCAG contrast, to'liq screen-reader audit, login/error'dan keyingi focus transfer, turli kichik telefon/browserlardagi layout, reduced motion va CDN CSP hali audit/test qilinmagan.

## Implemented va tavsiya

Implemented: oq-qizil, full-page public landing; konfiguratsiyadagi real limitlar, V2V capability/process cards, FAQ/footer; YouTube/MP4 source tabs va auth CTA. Auth sahifasi dark holatda saqlangan. Login'dan keyin workspace shu page'ning oq-qizil dizaynida qoladi va shaxsiy job gallery'ni API'dan oladi; form, SSE/polling progress, HLS player with MP4 fallback/download, admin actions va error/empty/loading holatlari saqlangan. Hech qanday competitor matni, logo, raqamlar, video asset, feedback form yoki to'lov ma'lumoti ko'chirilmagan.

The result player uses a light canvas, contain scaling, HLS-to-MP4 fallback, and an explicit fullscreen control. Exact source duration is displayed in `m:ss`; automatic voice mode chooses a matching male/female voice, while manual overrides remain available.

Tavsiya, lekin hali yo'q: Tailwind compiled/static assets va CSP/SRI, umumiy visual tokens/theme, pagination/filter/search, detailed job view, shared components faqat UI hajmi talab qilganda, keyboard/contrast/mobile browser regression suite.
