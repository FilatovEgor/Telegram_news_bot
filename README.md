# Telegram News Bot 2.0

A multi-source, AI-assisted editorial platform for discovering news, preparing reviewed drafts, translating them and publishing approved posts to Telegram channels.

**Current production baseline:** Python 3.13, aiogram 3, PostgreSQL 17, SQLAlchemy 2 / Alembic, Docker Compose, OpenAI GPT-6 Luna (gpt-6-luna). Redis is used for shared FSM state in webhook/multi-replica deployments.

> **Important:** AI output is a draft, not an editorial decision. Human review and explicit publish confirmation are required. Duplicate detection creates review candidates; it never silently deletes or merges articles.

## Start here

For a first deployment, follow [the deployment guide](docs/DEPLOYMENT.md) in order. It explains the difference between a fresh installation, an existing database, a single-instance bot and a multi-instance webhook stack.

### Quick start — single instance

Requirements: Docker Engine with the Compose plugin, a Telegram bot token, an OpenAI API key, Telegram administrator IDs and a Telegram channel where the bot can publish.

1. Clone the repository and enter its directory.
2. Copy the environment template and create the persistent PostgreSQL secret file:

~~~bash
cp .env.example .env
mkdir -p secrets
chmod 700 secrets
openssl rand -hex 32 > secrets/postgres_password.txt
chmod 644 secrets/postgres_password.txt
~~~

The `secrets` directory is private to its owner; the file is readable inside the application container, which runs as a non-root user. Docker Compose file-backed secrets use a read-only bind mount; file-source `uid`, `gid` and `mode` remapping is not supported by Compose. Do not change the file to mode 600 unless the container's user/group access has been deliberately configured and tested. See [secret permissions and lifecycle](docs/DEPLOYMENT.md#4-create-the-persistent-postgresql-password-secret).

3. Edit `.env`: set `BOT_TOKEN`, `OPENAI_API_KEY`, `ADMIN_IDS`, and the channel IDs. Do not put the PostgreSQL password in `.env`.
4. Validate the Compose files and required secret path:

~~~bash
docker compose config -q
~~~

5. Start PostgreSQL, apply migrations, then start the bot:

~~~bash
docker compose up -d db
docker compose --profile migration run --rm migrate
docker compose up --build -d bot
~~~

6. Check service status and logs:

~~~bash
docker compose ps
docker compose logs --tail=100 bot
~~~

The database password is read from the same persistent file on every start. Never regenerate it during a restart or ordinary redeployment. For an existing database, use its current PostgreSQL password in this file; see the migration instructions before changing an existing deployment.

## What the bot does

~~~mermaid
flowchart TD
    A["MRC + RSS sources"] --> B["Ingestion and PostgreSQL"]
    B --> C["Discovered articles"]
    C --> D["AI editorial draft"]
    D --> E["Human review and edit"]
    E --> F["Approve RU"]
    F --> G["Preview and confirm"]
    G --> H["Telegram RU channel"]
    F --> I["Translate to EN"]
    I --> J["Independent EN review"]
    J --> K["Approve, preview and confirm"]
    K --> L["Telegram EN channel"]
~~~

- **Ingestion:** MRC is enabled by default; RSS feeds are configurable. Source health, retries and run history are recorded.
- **Duplicate review:** canonical URL, content hash and title similarity produce candidate pairs for human review. Articles are not automatically discarded.
- **Editorial AI:** creates structured summaries, key points, entities and Telegram variants. Source-consistency checks do not prove that the source article is true.
- **Moderation:** administrators can edit, regenerate, approve or reject Russian and English drafts independently.
- **Publishing:** a preview and explicit confirmation are required after approval. Ambiguous Telegram send outcomes are not retried automatically, to reduce duplicate-post risk.
- **Operations:** PostgreSQL advisory locking coordinates ingestion; Redis provides shared FSM state when running multiple bot replicas.

## Deployment choices

| Deployment | Compose files | Intended use |
|---|---|---|
| Single instance, polling | `docker-compose.yml` | Default, simplest setup; one bot process |
| Single instance with Redis FSM | Base + `docker-compose.redis.yml` | Validate persistent FSM state |
| Domain HTTPS webhook | Base + Redis + webhook + worker overlays | Multi-replica bot behind a trusted reverse proxy on the same Docker network |
| IP-only HTTPS webhook | Base + Redis + webhook + worker + IP-TLS overlays | Ready-made multi-replica VPS deployment without a domain |

Do not run polling and webhook transports for the same Telegram bot simultaneously. Do not scale the polling service. The recommended multi-instance stack uses Redis, webhook ingress and a dedicated ingestion worker.

Detailed commands, firewall rules, upgrades, backups and recovery are in [Deployment](docs/DEPLOYMENT.md) and [Operations](docs/OPERATIONS.md).

## Documentation map

- [Deployment guide](docs/DEPLOYMENT.md) — prerequisites, fresh install, existing database, single-instance, domain webhook, IP-TLS webhook, upgrades and rollback.
- [Configuration reference](docs/CONFIGURATION.md) — every supported environment variable, defaults and practical examples.
- [Operations runbook](docs/OPERATIONS.md) — health checks, logs, backups, restore, secret handling and troubleshooting.
- [AI model benchmark](docs/benchmarking.md) — offline model evaluation and human scoring.
- [Duplicate detection benchmark](docs/duplicate-detection-benchmark.md) — synthetic benchmark, recall requirements and safe rollout.
- [Roadmap](docs/ROADMAP.md) — delivered capabilities and remaining work.
- [Original Phase 1 plan](docs/PHASE1_PLAN.md) — retained as a historical project record.

## Telegram control deck

Send `/start` to open the 🛰️ NEWS OPS control deck. The inline workflow guides an administrator through incoming articles, AI draft generation, RU review, approval, preview, publication confirmation and optional EN translation/review. The Audit Log is available from review cards.

Typical editorial sequence:

1. Open **Incoming articles** and select a story.
2. Generate an AI draft.
3. Inspect the RU review card, validation notes and variants. Edit or regenerate if needed.
4. Approve the RU version.
5. Preview the exact post and explicitly confirm publication to the RU channel.
6. If needed, create an EN translation, review it independently, approve it and explicitly confirm EN publication.

The AI cannot approve or publish. Slash commands remain available as an administrative fallback; see the [Operations runbook](docs/OPERATIONS.md#2-editorial-operations).

## Development

Python 3.13 is recommended. Install and run the checks:

~~~bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
ruff check .
python -m pytest
python -m compileall -q app migrations scripts
~~~

For database-backed tests and migrations, set `DATABASE_URL` to a disposable PostgreSQL database. The CI workflow starts PostgreSQL 17, installs development dependencies, runs Ruff, applies Alembic migrations, runs pytest, runs the duplicate-detection benchmark and compiles the application.

Useful Make targets: `make install`, `make lint`, `make test`, `make check`, `make run`, `make up`, `make down`, `make logs`.

## Security essentials

- Never commit `.env`, `secrets/`, API keys, bot tokens, database dumps, webhook certificates or private keys.
- Use the persistent PostgreSQL password file; do not generate a new password at container startup.
- Back up the PostgreSQL secret alongside the database backup. The PostgreSQL image uses `POSTGRES_PASSWORD_FILE` only during database initialization; changing the file does not rotate a password already stored in PostgreSQL.
- Keep PostgreSQL (5432), Redis (6379) and the bot webhook port (8080) private. In the IP-TLS stack, only Nginx publishes 443.
- Do not use `docker compose down -v` on a deployment with data you need to keep.
- Rotate any credential that has ever been committed or shared.
- TLS verification remains enabled for outbound requests.

## Current limitations

- OpenAI is the implemented AI provider. GigaChat settings are reserved for a future adapter; selecting `AI_PROVIDER=gigachat` currently fails explicitly.
- The included IP-only webhook stack uses a self-signed certificate and registers the public certificate with Telegram. For domain-based HTTPS, provide a trusted reverse proxy that shares the bot's Docker network.
- PostgreSQL advisory locks serialize ingestion work; they do not make long polling safe to scale.
- A Telegram send and a PostgreSQL commit cannot form one atomic transaction. SENDING/UNKNOWN publication states are deliberately conservative and require an operator to check the destination channel before intervention.
