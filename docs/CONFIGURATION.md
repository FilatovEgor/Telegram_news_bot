# Configuration reference

Settings are loaded by Pydantic Settings from environment variables (case-insensitive). Docker Compose loads the project-root .env file into application services. The committed .env.example is a template, not a production configuration. Do not copy secrets into tickets, screenshots or chat.

## Required and high-impact settings

| Variable | Default | Meaning |
|---|---|---|
| BOT_TOKEN | unset | Telegram Bot API token. Required to run the bot. |
| OPENAI_API_KEY | unset | OpenAI project key. Required when AI_PROVIDER=openai. |
| ADMIN_IDS | empty | Comma-separated numeric Telegram user IDs allowed to use admin workflows. Configure at least one. |
| PUBLISH_CHANNEL_ID | empty | Destination channel for Russian/source-language posts. |
| PUBLISH_CHANNEL_ID_EN | empty | Destination channel for English posts. |
| MODERATION_CHAT_ID | empty | Optional moderation chat ID. |
| DATABASE_URL | required | SQLAlchemy async PostgreSQL URL. Compose default: postgresql+asyncpg://newsbot@db:5432/newsbot |
| POSTGRES_PASSWORD_FILE | unset in application settings | Path to mounted password file. Compose services set /run/secrets/postgres_password. |
| POSTGRES_DB | newsbot in Compose | Initial database name for the official PostgreSQL image. |
| POSTGRES_USER | newsbot in Compose | Initial database role for the official PostgreSQL image. |

Compose supplies the database password through a persistent file-backed secret, not a plaintext POSTGRES_PASSWORD environment variable. The PostgreSQL image uses its password file only when initializing an empty data directory; changing the file does not rotate an existing database password. See [Deployment: persistent PostgreSQL secret](DEPLOYMENT.md#4-create-the-persistent-postgresql-password-secret).

## Telegram transport and webhook

| Variable | Default | Meaning |
|---|---|---|
| BOT_TRANSPORT | polling | polling for one process, webhook for webhook deployment. |
| DROP_PENDING_UPDATES | false | Whether pending Telegram updates may be discarded. Keep false in webhook mode. |
| WEBHOOK_BASE_URL | unset | Public HTTPS origin only, e.g. https://bot.example.com. Required in webhook mode. |
| WEBHOOK_PATH | /telegram/webhook | Absolute webhook path. |
| WEBHOOK_SECRET_TOKEN | empty | Optional explicit Telegram webhook secret override. Empty loads generated token file in Compose webhook overlays. |
| WEBHOOK_SECRET_TOKEN_FILE | unset | Path to generated webhook token file inside the container. Compose overlays set this. |
| WEBHOOK_CERTIFICATE_PATH | unset | Public PEM certificate path for an IP-address webhook. Set by IP-TLS overlay. |
| WEBHOOK_PUBLIC_IP | empty | VPS public IPv4 used by IP-only TLS overlay. |
| WEBHOOK_CERT_REGENERATE | false | Set true only during deliberate certificate replacement; return to false afterwards. |
| WEBHOOK_HOST | 0.0.0.0 | Internal webhook listener interface. |
| WEBHOOK_PORT | 8080 | Internal webhook listener port. Do not expose publicly. |

The base deployment uses polling. Webhook overlays override transport. Never run polling and webhook for the same bot token simultaneously. The IP-TLS overlay also configures the public certificate and Nginx reverse proxy.

## FSM and Redis

| Variable | Default | Meaning |
|---|---|---|
| FSM_STORAGE | memory | memory for one instance; redis for shared/persistent FSM state. |
| REDIS_URL | empty | Redis connection URL. Required when FSM_STORAGE=redis. |
| FSM_KEY_PREFIX | tgnews:fsm | Prefix for bot FSM keys. |
| FSM_STATE_TTL_SECONDS | 86400 | FSM state key TTL (24 hours). |
| FSM_DATA_TTL_SECONDS | 86400 | FSM data key TTL (24 hours). |

Redis is required for the recommended multi-instance deployment. Redis alone does not make polling safe to scale; webhook ingress is also required.

## AI provider and editorial limits

| Variable | Default | Meaning |
|---|---|---|
| AI_PROVIDER | openai | Implemented provider is openai. gigachat currently raises an explicit not-implemented error. |
| OPENAI_MODEL | gpt-6-luna | OpenAI model ID. |
| OPENAI_TEMPERATURE | 0.2 | Legacy model setting. GPT-6 Luna does not receive a custom temperature parameter. |
| GIGACHAT_CREDENTIALS | empty | Reserved for a future adapter; not usable currently. |
| GIGACHAT_MODEL | GigaChat | Reserved for a future adapter. |
| AI_REQUEST_TIMEOUT_SECONDS | 45 | Provider request timeout. |
| AI_RUN_TIMEOUT_SECONDS | 90 | Overall editorial/translation run timeout. |
| AI_RETRY_ATTEMPTS | 2 | Retry attempts after the initial provider call. |
| AI_RETRY_BASE_DELAY_SECONDS | 0.5 | Base delay for retry backoff. |
| AI_MAX_CONCURRENT_REQUESTS | 3 | Process-local total AI request concurrency. |
| AI_MAX_EDITORIAL_CONCURRENCY | 2 | Process-local editorial request concurrency. |
| AI_MAX_TRANSLATION_CONCURRENCY | 1 | Process-local translation request concurrency. |
| AI_MAX_TOOL_ROUNDS | 3 | Maximum allowlisted tool-call rounds (0–8). |
| AI_MAX_INPUT_CHARS | 24000 | Maximum input characters passed to editorial agent. |
| AI_MAX_COMPLETION_TOKENS_PER_REQUEST | 1000 | Per-request completion-token budget. |
| AI_MAX_COMPLETION_TOKENS_PER_ARTICLE | 1800 | Aggregate completion-token budget per article workflow. |
| AI_SUMMARY_MAX_WORDS | 200 | Maximum summary word count enforced by validation. |

Concurrency semaphores are process-local. Multiple bot/worker processes multiply aggregate request capacity. AI-generated content is always a draft; source-consistency validation is not independent fact-checking.

## News sources and ingestion

| Variable | Default | Meaning |
|---|---|---|
| MRC_ENABLED | true | Enable MRC adapter. |
| MRC_LISTING_URL | MRC AJAX listing endpoint | Listing endpoint used by MRC adapter. |
| RSS_FEEDS | empty | Comma-separated RSS/Atom feed URLs. |
| SOURCE_FETCH_LIMIT | 50 | Maximum listing items requested per source. |
| SOURCE_FETCH_CONCURRENCY | 4 | Maximum concurrent source fetch operations. |
| SOURCE_PERSIST_CONCURRENCY | 2 | Maximum concurrent source persistence operations. |
| SOURCE_PERSIST_BATCH_SIZE | 100 | Article batch size for persistence. |
| HTTP_TIMEOUT_SECONDS | 20 | HTTP request timeout. |
| HTTP_MAX_CONNECTIONS | 20 | Shared HTTP connection limit. |
| MRC_ARTICLE_CONCURRENCY | 5 | Maximum concurrent MRC article fetches. |
| SOURCE_RETRY_ATTEMPTS | 3 | Retry attempts for retryable source failures. |
| SOURCE_RETRY_BASE_DELAY_SECONDS | 0.25 | Base delay for retry backoff. |
| SOURCE_RETRY_MAX_DELAY_SECONDS | 4 | Maximum retry backoff delay. |
| SOURCE_REQUEST_INTERVAL_SECONDS | 0.2 | Shared minimum request spacing for source adapters. |
| INGESTION_INTERVAL_MINUTES | 60 | Scheduled ingestion interval. |
| INGESTION_SCHEDULER_ENABLED | true | Run scheduler in this process. Worker overlay disables it on bot replicas and enables it on worker. |

RSS example:

~~~dotenv
MRC_ENABLED=true
RSS_FEEDS=https://news.example.org/rss.xml,https://another.example.net/feed/
SOURCE_FETCH_LIMIT=50
SOURCE_FETCH_CONCURRENCY=4
SOURCE_PERSIST_CONCURRENCY=2
~~~

Each source has health state and run history. Tune retry and concurrency settings gradually using observed latency, error rates and database load.

## Duplicate detection

| Variable | Default | Meaning |
|---|---|---|
| DUPLICATE_LOOKBACK_DAYS | 30 | Age window for candidate article lookup. |
| DUPLICATE_TITLE_SIMILARITY_THRESHOLD | 0.92 | Python normalized-title similarity threshold, in (0, 1]. |
| DUPLICATE_CANDIDATE_LIMIT | 300 | Maximum recent candidates considered per incoming batch. |

Duplicate detection records candidate pairs for human review. It does not merge, delete, suppress or auto-reject articles. Do not change thresholds or candidate retrieval without benchmark and recall evidence; see [duplicate detection benchmark](duplicate-detection-benchmark.md).

## PostgreSQL pool and logging

| Variable | Default | Meaning |
|---|---|---|
| DB_POOL_SIZE | 5 | Persistent SQLAlchemy connections per process. |
| DB_MAX_OVERFLOW | 5 | Temporary connections above pool size. |
| DB_POOL_TIMEOUT_SECONDS | 30 | Maximum wait for a pool connection. |
| DB_POOL_RECYCLE_SECONDS | 1800 | Recycle connections after this many seconds. |
| DB_SLOW_QUERY_THRESHOLD_MS | 250 | Slow-query logging threshold in milliseconds. |
| LOG_LEVEL | INFO | Application log level. |
| TIMEZONE | UTC | Scheduler/application timezone. |

Maximum pool capacity is DB_POOL_SIZE + DB_MAX_OVERFLOW per process. Multiply by the maximum bot and worker process count, then reserve room for migrations, administration and monitoring. Ingestion advisory-lock coordination also uses a transient database connection. Do not raise pool limits without checking PostgreSQL capacity and observed pool pressure.

## Example profiles

Single-instance:

~~~dotenv
BOT_TRANSPORT=polling
FSM_STORAGE=memory
INGESTION_SCHEDULER_ENABLED=true
~~~

Multi-instance webhook:

~~~dotenv
# Compose webhook overlay overrides BOT_TRANSPORT to webhook.
BOT_TRANSPORT=polling
WEBHOOK_BASE_URL=https://bot.example.com
WEBHOOK_SECRET_TOKEN=
DROP_PENDING_UPDATES=false
FSM_STORAGE=redis
REDIS_URL=redis://redis:6379/0
~~~

For IP-only TLS, configure WEBHOOK_PUBLIC_IP instead of WEBHOOK_BASE_URL; the IP-TLS overlay constructs the HTTPS origin and certificate path.

### Running Python directly on the host

The Compose secret path /run/secrets/postgres_password exists only inside containers. If running Python directly on the host, unset POSTGRES_PASSWORD_FILE and provide a valid DATABASE_URL with the database password URL-encoded. Do not point a host process at the container-only secret path.

## Validation

- Pydantic validates numeric ranges, webhook URL shape, token format and required runtime settings.
- Settings.validate_runtime() checks required Telegram, Redis, AI and webhook settings when the app starts.
- Use docker compose config -q to validate Compose interpolation and overlay syntax.
- Never paste rendered configuration or environment dumps into public issues; they may contain secrets.
