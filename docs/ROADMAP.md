# Telegram News Bot 2.0 — current roadmap

This page reflects the repository at the current development baseline. The original implementation plan is retained in [PHASE1_PLAN.md](PHASE1_PLAN.md) as a historical record; use [README](../README.md), [Deployment](DEPLOYMENT.md), [Configuration](CONFIGURATION.md) and [Operations](OPERATIONS.md) for current instructions.

## Current architecture

- **Telegram:** aiogram 3 Bot API. Polling is the default single-instance transport; webhook is the multi-instance transport.
- **Sources:** MRC and configurable RSS adapters, bounded HTTP retries/concurrency and per-source run history.
- **Storage:** PostgreSQL 17, SQLAlchemy async and Alembic. Persistent PostgreSQL password file is provided through a Compose secret.
- **AI:** OpenAI GPT-6 Luna (gpt-6-luna) is the default implemented provider. GigaChat is not implemented yet.
- **Editorial:** structured RU draft, human moderation, independent EN translation/review and explicit publication confirmation.
- **Scale-out:** Redis FSM, PostgreSQL advisory lock, webhook ingress and a dedicated ingestion worker.
- **Deployment:** Docker Compose single-instance polling and multi-instance webhook overlays, including an IP-only TLS/Nginx stack.

## Delivered capabilities

### Foundation and ingestion
- Layered application packages for Telegram, services, sources, AI, persistence and scheduling.
- MRC adapter preserving the source's AJAX listing and article parsing behavior.
- Configurable RSS/Atom ingestion.
- PostgreSQL models and Alembic migrations; idempotent legacy SQLite importer.
- Bounded retry/backoff, request spacing and configurable fetch/persistence concurrency.
- Per-source health and append-only ingestion run history.
- Canonical URL/content-hash normalization and conservative duplicate-candidate detection.
- Duplicate candidate pairs remain pending human review; no automatic article deletion, suppression or merge.
- Duplicate-detection metrics and an isolated PostgreSQL trigram benchmark. No production pg_trgm candidate prefilter is enabled.

### AI editorial and moderation
- OpenAI tool-calling editorial agent with allowlisted local tools.
- Structured classification, summaries, key points, entities and Telegram variants.
- Source-consistency validation, prompt/version tracking, usage/attempt metadata and token/time budgets.
- Draft generation never approves or publishes.
- Button-driven control deck for incoming articles, draft generation, RU/EN review, edit, regenerate, approve, reject, preview and explicit publish confirmation.
- Append-only moderation/publishing audit history.
- Independent English translation and approval flow.

### Publishing safety
- Publication requires an approved language-specific output and an explicit confirmation.
- Publication reservation is stored before calling Telegram.
- Ambiguous sends remain SENDING/UNKNOWN and are not automatically retried, reducing duplicate-publication risk.
- Database uniqueness protects one publication reservation per article/destination.

### Deployment and operations
- Single-instance polling deployment with PostgreSQL.
- Optional Redis FSM overlay.
- PostgreSQL advisory-lock coordination for ingestion.
- Webhook overlay and dedicated worker for multi-instance deployments.
- IP-only TLS certificate generation and Nginx reverse proxy.
- Persistent PostgreSQL, webhook-token and TLS volumes.
- Configuration, deployment, backup/restore and troubleshooting documentation.

## Current deployment recommendation

Start with the single-instance polling deployment. Move to multi-instance only when required and after verifying memory, database connection budget, ingestion throughput and webhook delivery. For the multi-instance topology use Redis FSM + webhook transport + worker; never scale long polling.

See [Deployment](DEPLOYMENT.md) for exact Compose commands and [Configuration](CONFIGURATION.md) for tuning.

## Remaining work / explicit limitations

- **GigaChat provider:** settings exist, but the provider adapter is not implemented.
- **Telethon ingestion:** not implemented; the current sources use the Bot API only for bot interaction and MRC/RSS for news ingestion.
- **Domain webhook proxy:** the webhook overlay expects a trusted reverse proxy on the same Docker network. The repository includes a turnkey Nginx stack for IP-only TLS.
- **Production monitoring:** dashboards, alert routing, retention policy and restore drills still need to be configured for the chosen VPS/monitoring stack.
- **Duplicate prefilter optimization:** pg_trgm remains benchmark-only until production-like shadow evaluation demonstrates acceptable recall against reviewed data.
- **Capacity tuning:** choose bot/worker replicas, PostgreSQL pool sizes, HTTP concurrency and AI limits from measured VPS resource usage. Do not copy high-scale defaults blindly onto a small Droplet.

## Change and release discipline

- Implement substantial changes as reviewable pull requests.
- Each PR must pass all required CI checks on its final head commit before merge.
- Database migrations run explicitly as a deployment step, not automatically on application startup.
- Back up PostgreSQL and preserve the matching password secret before upgrades.
