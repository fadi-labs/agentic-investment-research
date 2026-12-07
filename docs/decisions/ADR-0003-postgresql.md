# ADR-0003: PostgreSQL as the system of record

- Status: Accepted (2026-12-04)
- Decision: PostgreSQL 16 in Docker, SQLAlchemy 2 and Alembic migrations. pgvector added only when RAG (extension E2) is built.
- Consequences: Same database for dev and demo (separate databases). Daily dump for backup.
