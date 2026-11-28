---
name: design-critic
description: Audits database schemas, REST/SSE API contracts, and UI/UX states (default, loading, empty, error). Use when designing tables, endpoints, or user screens.
---
# Database, API & UI/UX Design Audit

Audit the proposed design across 3 layers:

1. **PostgreSQL Schema:** Check normalization, primary/foreign keys, `NOT NULL` / `UNIQUE` constraints, and indexes for frequent queries.
2. **API Contract:** Check HTTP methods, status codes, consistent JSON error format, pagination, and idempotency.
3. **UI / UX States (if frontend is included):** Ensure every screen defines **Default, Loading (streaming), Empty, and Error** states with clear user feedback.
4. **Output Format (in Uzbek):**
   - Present issues in a compact table (`Muammo | Qayerda | Qanday tuzatish kerak`), then ask the user to confirm the revised design.