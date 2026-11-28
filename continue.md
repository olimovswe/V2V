# V2V Continue Handoff

## Bajarilgan ishlar
- [x] FastAPI skeleti, Pydantic config, SQLAlchemy modellari va health testlari bor.
- [x] `docs/design-doc.md` MVP arxitekturasi: 15 daqiqa, 20 soniya chunk, Redis lock, global cache.
- [x] Gemini model/voice/plan qarorlari tasdiqlandi:
  - STT `gemini-3.5-transcribe`
  - Translation `gemini-3.8-flash`
  - TTS flagship `gemini-3.8-flash-tts`
  - TTS fallback `gemini-3.8-flash-lite-tts`
  - Voice tanlash: foydalanuvchi preset tanlaydi
  - Free 10 daqiqa, Basic 30,000 UZS, Premium 59,000 UZS
- [x] TTS/translation/STT Gemini adapteri qo'shildi.
- [x] FFmpeg extract/mute/mux helperlari qo'shildi.
- [x] Job create/get va voice preset endpointlari qo'shildi.
- [x] Pydantic schema testlari, health testlari va Gemini API key guard testi qo'shildi.
- [x] `requirements.txt` va `.env.example` qo'shildi.

## Yaratilgan yangi fayllar
- [app/models/schemas.py](app/models/schemas.py)
- [app/services/gemini_dubbing.py](app/services/gemini_dubbing.py)
- [app/services/media.py](app/services/media.py)
- [app/api/dub.py](app/api/dub.py)
- [tests/test_dub_api.py](tests/test_dub_api.py)
- [tests/test_gemini_service.py](tests/test_gemini_service.py)
- [requirements.txt](requirements.txt)
- [.env.example](.env.example)

## Foydalanilgan model qarorlari
- `gemini-3.8-flash-midi` rasmiy model emas; bunday modelga chaqiruv qilinmagan.
- TTS uchun `google-genai >= 2.25.0`, `v1beta` va Interactions API ishlatiladi.
- Voice Design o'rniga MVP'da prebuilt/saqlangan `voice_...` presetlar ishlaydi.
- Real-time Live API vaqtincha yoqilmaydi; 20 soniyalik chunk pipeline default.

## Narx asoslari
- 10 soniya Flash TTS taxminan $0.00225, 10 daqiqada ~$0.135.
- 10 soniya Flash-Lite TTS taxminan $0.00075, 10 daqiqada ~$0.045.
- Transcribe taxminan $0.005/min, 10 daqiqada ~$0.05.
- FFmpeg, storage, CDN, Redis/PostgreSQL compute va payment fee alohida qo'shiladi.

## Qolgan production vazifalar
1. API key `.env`ga qo'yilgach `python -m pytest tests/test_health.py tests/test_dub_api.py tests/test_gemini_service.py -q` ishga tushirish.
2. In-memory `_jobs`ni PostgreSQL job state va Redis queuega almashtirish.
3. YouTube/MP4 download, 1080p validation, 15 daqiqa limit va max file size qo'shish.
4. 20 soniyalik audio chunk extraction, STT, Uzbek translation, TTS va mux pipeline'ni workerga ulash.
5. HLS packaging, original track mute, 1080p mux va object storage uploadni yakunlash.
6. Redis distributed lock, IP/user rate limit, quota reserve/release va refund logic qo'shish.
7. SSE progress stream va `GET /api/v1/dub/jobs/{job_id}` state polling tayyorlash.

## Test holati
- `GEMINI_API_KEY` `.env`ga tayyor deb tasdiqlangan.
- Foydalanuvchi `https://youtu.be/jNQXAC9IVRw` uchun test video dublyajiga huquqi borligini tasdiqladi.
- `.\\.venv\\Scripts\\python.exe` bilan `client.models.list()` chaqiruvi sandbox local network/proxy cheklovi sabab ishga tushmadi; model ro'yxati API kalitiga nisbatan real tasdiqlanmadi.
- `.\.venv\Scripts\python.exe -m pytest -v` ham xuddi shu sandbox cheklovi sabab ishga tushmadi.
- Pylance `problems` tekshiruvi o'zgargan config, service va test fayllarida xato topmadi.
- Real `run_dubbing_pipeline` ham API, YouTube download va media binary'lariga muhtoj; bu sandboxda hali bajarilmadi. `ready`/100% va ffprobe natijasi TASDIQLANMAGAN.

## 2026-11-29 model/fallback yangilanishi
- `gemini_model_text` defaulti `gemini-3.5-flash-lite`.
- Text fallback ketma-ketligi `gemini-3.6-flash` → `gemini-3.8-flash`.
- TTS default `gemini-3.8-flash-lite-tts`, fallback `gemini-3.8-flash-tts`.
- 404/NOT_FOUND model xatolarida retry qilmasdan keyingi modelga o'tadi.
- `tests/test_gemini_service.py` fallback tartibi, 429 va 404 ssenariylariga yangilandi.
- `.env.example` yangilandi. Haqiqiy `.env` tarkibidagi API key o'qilmagan/chiqarilmagan; unda model override bo'lsa, shu besh modelga mosligini local ravishda tekshirish kerak.