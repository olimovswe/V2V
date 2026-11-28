---
trigger: glob
globs: "*.py, pyproject.toml, requirements.txt"
description: "Python FastAPI async architecture, validation, error handling, and database standards."
---
# Python & FastAPI Production Standards

- **Strict Async:** Use `async def` for I/O routes, `httpx.AsyncClient` for external AI APIs, and async DB drivers (`asyncpg`). Never use `requests` or `time.sleep()` inside async routes.
- **Validation & Contracts:** Define strict Pydantic v2 schemas for all request bodies, query params, and AI structured outputs.
- **Resilience:** Wrap external LLM API calls with explicit timeouts, exponential backoff retries (for HTTP 429/503), and clean fallback error responses.
- **Database Efficiency:** Use connection pooling, index all foreign keys and lookup fields, and prevent N+1 queries.
- **Testing:** Every endpoint and service must have `pytest` (`pytest-asyncio`) tests covering valid flows, invalid inputs, and AI provider failures.