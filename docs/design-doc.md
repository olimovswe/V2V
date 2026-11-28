# V2V — Design Doc v1

## 1. Muammo
O'zbek tilida so'zlashuvchi talabalar va tomoshabinlar ingliz/rus tilidagi ta'limiy videolar (CS50, MIT) va filmlarni tushunishda til to'sig'iga duch keladi. Mavjud subtitrlar ko'rishni chalg'itadi, qo'lda qilinadigan dublyaj esa qimmat va sekin.

## 2. Talablar
### Funksional (MVP v1)
- Foydalanuvchi ro'yxatdan o'tadi (JWT auth) va har bir foydalanuvchiga bepul daqiqa kvotasi beriladi (10 daqiqa).
- YouTube link yoki `.mp4` fayl (MVP'da maksimal 15 daqiqagacha) yuklash.
- Videoni 20 soniyalik bo'laklarda o'zbek tiliga tarjima qilib, asl ovoz tembri va fon musiqasini saqlagan holda HLS stream sifatida qaytarish.
- Oldin tarjima qilingan videolarni global keshdan bir zumda ochish.

### Nofunksional (10,000+ user uchun)
- **Tezlik:** Birinchi 20 soniyalik bo'lak `< 12 soniya` ichida ijroga tayyor bo'lishi kerak (*Time-to-First-Frame*).
- **Xavfsizlik va xarajat:** Redis orqali user va IP bo'yicha rate limiting; balansi tugagan user uchun AI pipeline umuman ishga tushmasligi shart.
- **Ishonchlilik:** Tashqi AI API (Whisper/LLM/TTS) uzilib qolsa, faqat o'sha bo'lak 3 marta *exponential backoff* bilan qayta uriniladi, butun video kuyib ketmaydi.

### Qamrovdan tashqarida (v2 ga qoldiriladi)
- Lab harakatini o'zgartirish (*Lip-sync video generation*), 2 soatlik filmlar, jonli efir (*live stream*) tarjimasi.

## 3. Data Model (PostgreSQL)
| Jadval | Asosiy ustunlar | Indeks va cheklovlar (*Constraints*) |
| :--- | :--- | :--- |
| `users` | `id (UUID PK)`, `email`, `password_hash`, `free_seconds_left (INT)`, `created_at` | `UNIQUE(email)`, `CHECK (free_seconds_left >= 0)` |
| `videos` | `id (UUID PK)`, `source_type (youtube/upload)`, `external_id`, `duration_sec`, `status`, `hls_manifest_url` | `UNIQUE(source_type, external_id)` — global kesh kaliti |
| `dub_jobs` | `id (UUID PK)`, `user_id (FK)`, `video_id (FK)`, `target_lang`, `status (queued/processing/ready/failed)`, `progress_pct` | `INDEX(user_id, created_at DESC)` |
| `video_chunks` | `id (UUID PK)`, `video_id (FK)`, `chunk_index (INT)`, `start_sec`, `end_sec`, `audio_url`, `status` | `UNIQUE(video_id, chunk_index)` — parallel worker'lar ustma-ust yozmasligi uchun |

## 4. Asosiy API Endpoint'lar
- `POST /api/v1/dub/jobs` — YouTube URL yoki video qabul qiladi, keshni tekshiradi, kvotani band qiladi va `job_id` qaytaradi (`HTTP 202 Accepted`).
- `GET /api/v1/dub/jobs/{job_id}/stream` — **SSE (Server-Sent Events)** orqali har bir bo'lak tayyor bo'lganda frontend'ga real-time xabar yuboradi.
- `GET /api/v1/videos/{video_id}/playlist.m3u8` — Tayyor bo'lgan o'zbekcha audio-trekni videoga sinxronlangan holda uzatadi.

## 5. Chegaraviy holatlar (*Edge Cases*)
- **Tarjima matni asl nutqdan uzun chiqsa:** Inglizcha 3 soniyalik gap o'zbekchada 5 soniya chiqsa, TTS tezligini `1.15x` gacha avtomatik moslash yoki LLM'ga maksimal bo'g'in cheklovi berish.
- **Bir xil videoni bir vaqtda 50 ta user so'rasa:** Redis Distributed Lock (`lock:video:{external_id}`) qo'yiladi — faqat 1-user uchun AI ishlaydi, qolgan 49 tasi o'sha jarayon natijasini kutadi.

## 6. Tasdiqlangan Gemini Pipeline

| Bosqich | Model/API | Vazifa |
| :--- | :--- | :--- |
| STT + segment | `gemini-3.5-transcribe` | Audio chunk'ni matnga, word timestamps va speaker segmentlarga ajratish |
| Tarjima | `gemini-3.8-flash` | Kontekstni saqlab ingliz/rusdan o'zbek tiliga tarjima qilish |
| TTS flagship | `gemini-3.8-flash-tts` | Studio sifati, ko'p nutqiy sematika, Uzbek talaffuzi |
| TTS MVP fallback | `gemini-3.8-flash-lite-tts` | API xatoliklarida yoki bulk batch uchun arzonroq fallback |
| Voice persona | Gemini Voice Design | Erkak, ayol, bola, narrator persona'larini `voice_...` ID sifatida saqlash |

Real-time Live API `gemini-3.8-live` `MVP` uchun STT/TTS pipeline o'rniga ishlatilmaydi. Chunk asosidagi asosiy pipeline belgilangan 20 soniyalik HLS vaqtini beradi; Live API ulanish vaqti 10 daqiqa chekloviga ega.

## 7. Voice Mapping

- Foydalanuvchi job yaratishda `narrator`, `male`, `female`, `child`, `male-deep`, `female-warm` voice persona'lardan birini tanlaydi.
- STT output'dagi har bir speaker boshqa persona'ga aytiladi. Mavjud custom persona yo'q bo'lsa, production-approved default persona ishlatiladi.
- Doimiy vokal xususiyatlari Voice Design `prompted` obyektida saqlanadi.
- Turn-level hissiyot va tezlik faqat `speech_metadata.style` orqali beriladi; matn ichiga `"Say cheerfully"` kabi ko'rsatma qo'yilmaydi.
- Bola ovozi uchun avtomatik gender/age aniqlash `MVP`ga kiritilmaydi; explicit foydalanuvchi tanlovi ishlatiladi.

## 8. Video va Audio Mux

- Har bir 20 soniyalik chunk'da original audio track chiqariladi va dublyaj audio bilan o'rnatiladi.
- FFmpeg original audio trackni mute qiladi (`-an`, `volume=0`) yoki mux'dan oldin trackni olib tashlaydi.
- Dublyaj audio 24 kHz mono WAV/PCM sifatida chiqadi, so'ng FFmpeg orqali video davomiyligi bilan pad/trim qilinadi.
- 1080p videoda encoder preset va bitrate job planiga qarab saqlanadi.
- Yakuniy output HLS `.m3u8` sifatida segmentlanadi; SA/BE bo'limlarida S3/R2-compatible object storage ishlatiladi.

## 9. Narxlash MVP

| Plan | Kvota | Narx | Cheklov |
| :--- | :--- | :--- | :--- |
| Free | 10 daqiqa umrbod | 0 UZS | Har kunda yangi kvota berilmaydi; 1080p, 15 daqiqa limit |
| Basic | 30 kun ichida 300 daqiqa | 30,000 UZS | 1080p, priority queue emas |
| Premium | 30 kun ichida 900 daqiqa | 59,000 UZS | 1080p, priority queue, tezroq qayta urinishlar |

Narxlar Gemini API, FFmpeg compute, PostgreSQL/Redis, object storage va CDN o'zgaruvchan xarajatlaridan keyin margin asosida qisqartirilishi mumkin. 2026-11-28 narxida 10 daqiqalik flagship TTS taxminan $0.135; Transcribe taxminan $0.05; 1080p mux, storage va compute alohida qo'shiladi.