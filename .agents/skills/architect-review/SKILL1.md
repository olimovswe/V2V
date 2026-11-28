---
name: architect-review
description: Audits AI application architecture for 10k+ user scalability, async SSE streaming, Redis background queues, and LLM API cost control. Use when planning features, Design Docs, or system architecture.
---
# AI Production Architecture Audit

When the user proposes an AI feature, workflow, or Design Doc:

1. **Do NOT write code yet.** Audit the architecture first.
2. **Evaluate 4 Production Pillars:**
   - **Concurrency & Latency:** Will slow AI responses (5–30s) exhaust workers? Should this use Server-Sent Events (SSE) streaming or a Redis background queue?
   - **Cost & Abuse Control:** Can a single user or bot spam the endpoint and drain API credits? Are max token limits, input caps, and Redis rate limits defined?
   - **Data & State Growth:** Will chat history, logs, or embeddings bloat PostgreSQL? Are pagination, TTL, and indexes planned?
   - **Failure Modes:** What happens when the AI provider times out, returns HTTP 429/500, or outputs invalid JSON?
3. **Output Format (in Uzbek):**
   - **Kuchli tomonlari:** 1–2 bullet points on solid architectural choices.
   - **Eng xavfli 3 ta muammo (10,000+ userda):** Ranked by severity, explaining *why* each breaks in production.
   - **Aniq savollar:** 2–3 focused questions the user must answer before coding starts.