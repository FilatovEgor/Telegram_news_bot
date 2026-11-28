# Telegram News Bot 2.0 — original Phase 1 plan (historical)

> This file records the initial project plan and decisions. It is intentionally retained for project history, but some details were superseded. **Do not use it as the current setup guide.** The current model, runtime, configuration and deployment instructions are in [README](../README.md), [Deployment](DEPLOYMENT.md), [Configuration](CONFIGURATION.md) and [Operations](OPERATIONS.md).

## Initial decisions and what changed

| Original plan | Current implementation |
|---|---|
| GPT-4 primary provider | OpenAI GPT-6 Luna (gpt-6-luna) is the default implemented provider. |
| Secrets in environment configuration | Telegram/OpenAI credentials remain environment settings; PostgreSQL password is now a persistent file-backed Compose secret. |
| Single polling deployment | Single polling remains the default; optional Redis/webhook/worker overlays support multi-instance deployment. |
| MRC plus configurable RSS | Implemented MRC and RSS adapters with health/run history and bounded ingestion. |
| Human moderation before publishing | Implemented button-driven review, edit, regenerate, approve/reject, preview and explicit publish confirmation. |

## Original Phase 1 deliverables

1. Establish application layers for startup, Telegram, AI, sources, business services, persistence and scheduling.
2. Keep credentials and runtime data out of Git.
3. Preserve MRC listing/article semantics while using verified async HTTP requests.
4. Add configurable RSS and a source-adapter registry.
5. Add PostgreSQL models and Alembic migrations for sources, articles, AI outputs, editorial actions, publications and admins.
6. Add an idempotent, read-only-source importer for the legacy SQLite motor table.
7. Add a bounded editorial agent with local validation/formatting tools. No agent tool may publish; human approval remains mandatory.
8. Add admin-only ingestion, scheduled ingestion, Docker Compose and CI.

The foundation was delivered and expanded in later phases. The legacy SQLite importer preserves source data and is safe to rerun. Keep original SQLite files outside Git and Docker build contexts.

## Original acceptance criteria

- Ruff, pytest and compile checks pass in CI.
- The app connects to PostgreSQL and starts aiogram polling with valid configuration.
- Manual and scheduled ingestion share one source registry.
- Re-discovered articles are idempotent by source and external ID.
- MRC fetches use normal TLS verification, timeouts and bounded concurrency.
- The SQLite importer reads source data in read-only mode and is safe to rerun.
- No environment secrets, production database, SQLite archive, bytecode or runtime data are committed.

For current delivery status and remaining work, see [ROADMAP.md](ROADMAP.md).
