# Deployment guide

This is the end-to-end runbook from an empty host to a running bot. The default installation is a **single polling bot**. Multi-replica webhook mode is a separate architecture.

## 1. Choose a deployment mode

| Mode | Components | Use |
|---|---|---|
| Single-instance polling | PostgreSQL + one bot | Recommended first deployment |
| Polling + Redis | PostgreSQL + Redis + one bot | Persist FSM state on one instance |
| Domain webhook | PostgreSQL + Redis + bot replicas + worker + external HTTPS proxy | You operate a trusted reverse proxy on the same Docker network |
| IP-only webhook | PostgreSQL + Redis + bot replicas + worker + included Nginx TLS proxy | VPS has a public IPv4 but no domain |

Telegram updates use either polling or webhook. Never run both transports for the same bot token. Polling is single-consumer: do not scale it. The supported multi-replica layout is Redis FSM + webhook ingress + dedicated worker.

## 2. Prerequisites

- Docker Engine and Docker Compose v2 plugin.
- Git.
- Outbound HTTPS access to Telegram, OpenAI and configured news sources.
- For production: firewall, persistent disk, secure backup destination and monitoring.
- Python 3.13 recommended for host-side scripts; Docker images use Python 3.13.

Check tools:

~~~bash
docker --version
docker compose version
git --version
~~~

Create a Telegram bot with BotFather. Add it to the destination channels as an administrator with permission to post. Obtain numeric Telegram user IDs for administrators. If using a moderation group, add the bot and configure its chat ID. Keep the bot token private.

Create an OpenAI API key and configure it for the project. The default model is **gpt-6-luna**; API usage may incur charges. OpenAI is the implemented provider. GigaChat fields are reserved, but its adapter is not implemented; **AI_PROVIDER=gigachat** is not a working deployment option.

## 3. Get the code and configure the bot

~~~bash
git clone https://github.com/FilatovEgor/Telegram_news_bot.git
cd Telegram_news_bot
git checkout develop
cp .env.example .env
~~~

Edit **.env**. Minimal single-instance example:

~~~dotenv
BOT_TOKEN=your_telegram_bot_token
OPENAI_API_KEY=your_openai_api_key
ADMIN_IDS=123456789
PUBLISH_CHANNEL_ID=-1001234567890
PUBLISH_CHANNEL_ID_EN=-1009876543210

MRC_ENABLED=true
RSS_FEEDS=https://example.org/rss.xml,https://another.example/feed.xml

BOT_TRANSPORT=polling
FSM_STORAGE=memory
INGESTION_SCHEDULER_ENABLED=true
~~~

Replace all sample values. **ADMIN_IDS** is a comma-separated list of numeric Telegram user IDs, not usernames. Channel IDs are commonly negative numbers. Do not put the PostgreSQL password in **.env**. See [Configuration reference](CONFIGURATION.md) for all settings.

## 4. Create the persistent PostgreSQL password secret

The base Compose file expects **./secrets/postgres_password.txt** on the host and mounts it at **/run/secrets/postgres_password** inside PostgreSQL, bot, migration and worker containers.

For a new database, create the file once:

~~~bash
mkdir -p secrets
chmod 700 secrets
openssl rand -hex 32 > secrets/postgres_password.txt
chmod 644 secrets/postgres_password.txt
~~~

The private directory prevents other host users from traversing to the file. The file is mode 644 so the non-root application process inside its container can read the bind-mounted secret. Local Docker Compose file-backed secrets use read-only bind mounts; **uid**, **gid** and **mode** remapping are not implemented for file sources. Do not change the file to mode 600 unless matching container UID/GID access has been deliberately configured and tested. See the [Docker Compose secrets guide](https://docs.docker.com/compose/how-tos/use-secrets/) and [Compose service specification](https://docs.docker.com/reference/compose-file/services/#secrets).

This file is persistent configuration:
- Never generate a new value at every Compose startup.
- Never delete or replace it during routine redeployments.
- Back it up securely with PostgreSQL.
- Keep its directory private and backup access restricted.
- The same value is used by PostgreSQL, app, migration and worker services.

The official PostgreSQL image reads **POSTGRES_PASSWORD_FILE** when it initializes an empty data directory. If **postgres_data** already contains a database, changing the file does **not** change the password already stored in PostgreSQL.

### Existing database

If PostgreSQL was initialized with **POSTGRES_PASSWORD**, put that exact current password into **secrets/postgres_password.txt** before removing the old environment variable. Do not generate a different password and expect PostgreSQL to adopt it. The app reads this file to construct its SQLAlchemy connection URL.

Password rotation is a separate maintenance operation: change the PostgreSQL role password and the secret file together, recreate dependent services, and verify connectivity. Replacing the file alone is not rotation.

## 5. Validate and deploy the default single-instance bot

Validate Compose configuration:

~~~bash
docker compose config -q
~~~

Deploy:

~~~bash
# Start PostgreSQL and wait for its healthcheck.
docker compose up -d db
docker compose ps

# Apply schema changes explicitly, once per release.
docker compose --profile migration run --rm migrate

# Build and start one polling bot.
docker compose up --build -d bot

# Inspect health and logs.
docker compose ps
docker compose logs --tail=100 bot
~~~

The bot does not run Alembic automatically. Migrations are a separate deployment step and must complete before the new application version starts.

The base stack uses PostgreSQL 17 with the persistent **postgres_data** volume, one long-polling bot, in-memory FSM and in-process scheduled ingestion. **docker compose down** preserves named volumes. **Never use docker compose down -v** unless you intend to delete persistent data.

## 6. Optional: one instance with Redis FSM

Redis is not required for the default polling deployment. To validate Redis-backed FSM on one instance:

~~~bash
docker compose up -d db
docker compose --profile migration run --rm migrate
docker compose -f docker-compose.yml -f docker-compose.redis.yml up --build -d bot
docker compose -f docker-compose.yml -f docker-compose.redis.yml ps
docker compose -f docker-compose.yml -f docker-compose.redis.yml logs --tail=100 bot redis
~~~

This enables **FSM_STORAGE=redis** and Redis AOF persistence. It does **not** make polling safe to scale. Do not use **--scale bot** with polling.

## 7. Multi-instance deployment with a domain

Use this only when a trusted HTTPS reverse proxy/load balancer can reach the bot over a private Docker network.

Set in **.env**:

~~~dotenv
BOT_TRANSPORT=polling
WEBHOOK_BASE_URL=https://bot.example.com
WEBHOOK_SECRET_TOKEN=
DROP_PENDING_UPDATES=false
~~~

The webhook overlay overrides the transport and provisions a persistent secret token in the **webhook_secret** volume. Leave **WEBHOOK_SECRET_TOKEN** blank to use the generated value. It is separate from the PostgreSQL password secret.

The proxy must terminate public HTTPS, forward **POST /telegram/webhook** to bot port 8080, share the relevant Docker network, preserve Telegram's **X-Telegram-Bot-Api-Secret-Token** header and keep 8080 private. The overlay does not publish 8080 to the host.

~~~bash
docker compose up -d db
docker compose --profile migration run --rm migrate

docker compose \
  -f docker-compose.yml \
  -f docker-compose.redis.yml \
  -f docker-compose.webhook.yml \
  -f docker-compose.worker.yml \
  up --build -d --scale bot=3 --scale worker=1
~~~

Use the same Compose file list for all subsequent **ps**, **logs**, **stop**, **down** and **exec** commands. Bot replicas share Redis FSM and PostgreSQL. The worker owns scheduled ingestion; bot replicas have their scheduler disabled. PostgreSQL advisory locks serialize ingestion attempts.

## 8. Multi-instance deployment with included IP-only TLS

This mode is for a VPS with a stable public IPv4 and no domain. It creates a self-signed certificate with the IP in its subject alternative name, runs Nginx on public port 443 and uploads the public PEM certificate to Telegram during webhook registration. The private key is mounted only into Nginx.

### Firewall

Allow inbound TCP 22 for SSH (preferably restricted to your administration IP) and TCP 443 for Telegram webhook traffic. Do not expose TCP 80, 8080, 5432 or 6379. Configure both the cloud firewall and host firewall. Docker-published ports can bypass simplistic UFW expectations; verify effective rules and externally reachable ports.

### Configure .env

~~~dotenv
BOT_TRANSPORT=polling
WEBHOOK_PUBLIC_IP=203.0.113.10
WEBHOOK_SECRET_TOKEN=
WEBHOOK_CERT_REGENERATE=false
DROP_PENDING_UPDATES=false
~~~

Replace the example IP with the VPS public IPv4. The overlay overrides polling to webhook. Leave the webhook secret blank to generate and persist it in **webhook_secret**. Never commit certificate or private-key files.

### Deploy

~~~bash
docker compose up -d db
docker compose --profile migration run --rm migrate

docker compose \
  -f docker-compose.yml \
  -f docker-compose.redis.yml \
  -f docker-compose.webhook.yml \
  -f docker-compose.worker.yml \
  -f docker-compose.ip-tls.yml \
  up --build -d --scale bot=3 --scale worker=1
~~~

Inspect the stack:

~~~bash
docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml ps

docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml logs --tail=100 proxy bot worker db redis
~~~

The public URL is **https://203.0.113.10/telegram/webhook** for the example IP. Only Nginx publishes port 443. Bot port 8080 is internal; PostgreSQL and Redis are not published. Verify Telegram's **getWebhookInfo**: URL matches the public IP, **has_custom_certificate** is true and **last_error_message** is empty. Do not put the bot token in shared commands, screenshots or logs.

### Replace the certificate after an IP change

The certificate and private key live in persistent Docker volumes. The generator checks the existing certificate against **WEBHOOK_PUBLIC_IP**. If the IP changes:

1. Stop proxy and bot.
2. Set **WEBHOOK_CERT_REGENERATE=true** in .env.
3. Run the **certgen** one-shot service with the same five Compose files.
4. Set **WEBHOOK_CERT_REGENERATE=false**.
5. Recreate proxy and bot; verify **getWebhookInfo**.

~~~bash
docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml stop proxy bot
docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml run --rm certgen
~~~

Do not delete certificate volumes during an ordinary redeploy.

## 9. Upgrade an existing deployment

For each release:

1. Take a database backup and verify the PostgreSQL secret file is present.
2. Fetch the intended branch/release and inspect its changes.
3. Rebuild images.
4. Start PostgreSQL if needed.
5. Run Alembic migrations exactly once.
6. Recreate bot/worker/proxy using the same Compose overlay list as the current deployment.
7. Check health, logs, Telegram webhook status (webhook mode) and **/sources**.
8. Keep the pre-upgrade backup until the new release is verified.

Single-instance example:

~~~bash
git fetch origin
git checkout develop
git pull --ff-only origin develop
docker compose build
docker compose up -d db
docker compose --profile migration run --rm migrate
docker compose up -d --force-recreate bot
docker compose ps
docker compose logs --tail=200 bot
~~~

For multi-instance deployments, use the exact same **-f** list for build, migration and up. Do not accidentally start a polling bot while webhook replicas are active.

## 10. Import the legacy SQLite archive

Keep the source database outside Git and make a protected backup. Run from the repository root in a Python environment with project dependencies installed and **DATABASE_URL** pointing at the target PostgreSQL database:

~~~bash
python -m scripts.import_legacy_sqlite /path/to/storage.db --dry-run
python -m scripts.import_legacy_sqlite /path/to/storage.db
~~~

The importer reads SQLite in read-only mode and is idempotent on source and external ID. Legacy **Send** means the old bot sent an item to moderation; it does not mean published.

## 11. Rollback and stop

A code rollback does not automatically roll back database schema changes. Before rolling back an older image, verify it supports the current schema. If a migration is not backward-compatible, restore a database backup in a controlled recovery environment rather than guessing at reverse migrations.

Stop the default stack without deleting persistent data:

~~~bash
docker compose down
~~~

For webhook mode, include all overlays used at deployment. Never append **-v** when PostgreSQL, Redis, webhook token or TLS certificate volumes must be preserved.

IP-TLS stop command:

~~~bash
docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml down
~~~

Before switching back to polling, stop webhook services and remove/disable webhook delivery for the bot. Never run both transports at once.

## Related guides

- [Configuration reference](CONFIGURATION.md)
- [Operations runbook](OPERATIONS.md)
- [Project overview](../README.md)


## Ansible automation

For repeatable provisioning of a fresh Ubuntu/Debian VPS, the repository includes an Ansible playbook in [\`ansible/\`](../ansible/README.md). It installs Docker Engine and Compose, configures host UFW, checks out a reviewed bot revision, creates or preserves the PostgreSQL password secret, renders a protected \`.env\` from Ansible Vault, applies Alembic migrations, and starts the IP-only HTTPS webhook stack.

Start with the [Ansible deployment instructions](../ansible/README.md). The default is one bot replica plus one ingestion worker, Redis FSM and the included Nginx IP-TLS proxy. Configure the DigitalOcean Cloud Firewall separately; allow SSH only from your administrator IP and TCP 443 publicly. Do not expose 8080, 5432 or 6379.

The playbook is intended for a fresh host/database. If reusing an existing PostgreSQL volume, provide the database's current password in the encrypted vault before the first run. The playbook never rotates an existing database password.


## Ansible provisioning for a remote VPS

The repository includes an Ansible playbook for provisioning and deploying the IP-only HTTPS webhook stack. Supported remote operating systems are maintained Ubuntu and Debian releases, plus Rocky Linux 8, 9 and 10. The playbook selects APT/UFW on Ubuntu and Debian, or DNF/firewalld on Rocky Linux. Rocky Linux keeps SELinux enforcing; the playbook installs the Docker SELinux policy and labels the host-backed PostgreSQL secret for container access.

Start with the [Ansible deployment guide](../ansible/README.md), which explains inventory, encrypted credentials, preflight checks, firewall lockout prevention, the first deployment, health checks and safe updates. The [main README](../README.md#automated-vps-deployment-with-ansible) also contains the deployment flow diagram and a concise walkthrough.

Ansible runs from your workstation and connects over SSH. It does not configure the cloud-provider firewall: allow SSH only from your administrator IP/CIDR and HTTPS TCP 443 publicly. Do not expose bot 8080, PostgreSQL 5432 or Redis 6379.

The default deployment is one bot replica and one dedicated ingestion worker. For a fresh database volume, Ansible generates and preserves the PostgreSQL password file. If reusing an initialized database, supply its exact current password in the encrypted Vault before running the playbook. The playbook does not rotate existing database credentials.
