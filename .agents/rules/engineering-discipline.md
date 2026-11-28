---
trigger: always_on
---
# Production Discipline & Low-Token Rules

1. **Plan Before Code:** Never generate implementation code until requirements, data flow, edge cases, and API contracts are agreed upon.
2. **Minimal Token Output:**
   - Never rewrite entire files when changing a single function. Output only the modified block with clear context.
   - Skip introductory filler, summaries, and obvious comments.
3. **Explainable Code Rule:** Keep functions modular and readable. After generating non-trivial logic, ask 1 short verification question to confirm the user understands how it works under the hood.
4. **Cost & Abuse Protection:** Every AI-facing endpoint must enforce authentication, input length limits, and Redis rate limiting.
5. **No Blocking I/O:** Never block the FastAPI event loop with synchronous HTTP calls, file reads, or heavy CPU loops.