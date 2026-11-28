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

### Deployment architecture

The project supports two deployment shapes. Start with the single-instance layout unless you specifically need multiple bot replicas or webhook ingress.

**A. Single-instance polling (default)**

~~~mermaid
flowchart TB
    TG["Telegram Bot API"] <-->|"Long polling / send messages"| BOT["Bot container\n(aiogram + FSM + scheduler)"]
    BOT <-->|"SQLAlchemy"| DB[("PostgreSQL 17\narticles, drafts, audit, sources")]
    BOT -->|"AI draft / translation requests"| AI["OpenAI API"]
    BOT -->|"Fetch scheduled feeds"| NEWS["MRC + RSS sources"]
    BOT -->|"Publish after human confirmation"| TG
    ADMIN["Administrator\nTelegram control deck"] <-->|"Review, edit, approve, confirm"| TG
~~~

- One bot container handles Telegram long polling, administrator workflows and scheduled source ingestion.
- PostgreSQL stores articles, drafts, publication state, source runs and audit data.
- The bot calls OpenAI when an administrator requests draft generation or translation.
- No reverse proxy or Redis is required for this default mode. FSM state is in memory and is lost when the bot process restarts.

**B. Multi-instance webhook deployment**

~~~mermaid
flowchart TB
    TG["Telegram Bot API"] -->|"HTTPS :443"| PROXY["Trusted reverse proxy\n(Nginx / Traefik / Caddy)"]
    PROXY -->|"Private Docker network\nPOST /telegram/webhook :8080"| BOTS["Bot replicas\n(webhook handlers + FSM)"]
    ADMIN["Administrators"] <-->|"Telegram review and publishing workflow"| TG
    BOTS <-->|"Shared FSM state"| REDIS[("Redis 7\nAOF persistence")]
    BOTS <-->|"Articles, drafts, audit"| DB[("PostgreSQL 17")]
    WORKER["Dedicated ingestion worker\n(scheduler + source polling)"] -->|"Fetch"| NEWS["MRC + RSS sources"]
    WORKER <-->|"Persist articles / source runs"| DB
    BOTS -->|"Draft / translation requests"| AI["OpenAI API"]
~~~

- The reverse proxy is the only public application ingress. It terminates trusted HTTPS on port 443 and forwards the webhook path to bot port 8080 over a private Docker network.
- Bot replicas share Redis-backed FSM state and PostgreSQL. Webhook mode replaces polling; do not leave a polling bot running for the same token.
- The dedicated worker owns scheduled ingestion. Bot replicas have their ingestion scheduler disabled, preventing every replica from fetching the same feeds.
- PostgreSQL advisory locks serialize ingestion attempts. Redis AOF preserves shared FSM state across Redis restarts.
- Publish only proxy port 443 to the host. Keep bot port 8080, PostgreSQL 5432 and Redis 6379 private. The proxy and bot must share a Docker network; see the domain HTTPS example below.

**Which Compose files make up each layout?**

| Role | Compose files |
|---|---|
| Single-instance polling | `docker-compose.yml` |
| Single instance with Redis FSM | `docker-compose.yml` + `docker-compose.redis.yml` |
| Domain-based webhook | Base + Redis + webhook + worker overlays, plus your trusted proxy service |
| IP-only webhook | Base + Redis + webhook + worker + `docker-compose.ip-tls.yml` |

For exact commands, environment variables, firewall rules, upgrades, backups and recovery, see [Deployment](docs/DEPLOYMENT.md) and [Operations](docs/OPERATIONS.md).

## Documentation map

- [Ansible VPS deployment](ansible/README.md) — provision Ubuntu, Debian or Rocky Linux and deploy the IP-TLS webhook stack.
- [Read-only VPS diagnostics agent](docs/REMOTE_MANAGEMENT.md) — install and operate the restricted SSH/MCP diagnostics process.
- [Deployment guide](docs/DEPLOYMENT.md) — prerequisites, fresh install, existing database, single-instance, domain webhook, IP-TLS webhook, upgrades and rollback.
- [Configuration reference](docs/CONFIGURATION.md) — every supported environment variable, defaults and practical examples.
- [Operations runbook](docs/OPERATIONS.md) — health checks, logs, backups, restore, secret handling and troubleshooting.
- [AI model benchmark](docs/benchmarking.md) — offline model evaluation and human scoring.
- [Duplicate detection benchmark](docs/duplicate-detection-benchmark.md) — synthetic benchmark, recall requirements and safe rollout.
- [Roadmap](docs/ROADMAP.md) — delivered capabilities and remaining work.
- [Original Phase 1 plan](docs/PHASE1_PLAN.md) — retained as a historical project record.


## Automated VPS deployment with Ansible

If you want to run the bot on a remote VPS, the repository includes an Ansible playbook. It turns a clean Linux server into a running Telegram News Bot deployment: installs Docker, configures the host firewall, prepares persistent secrets, runs database migrations and starts the containers.

### Supported remote operating systems

| Server OS | Package manager | Host firewall | Docker source |
|---|---|---|---|
| Ubuntu (maintained releases) | APT | UFW | Docker's official APT repository |
| Debian (maintained releases) | APT | UFW | Docker's official APT repository |
| Rocky Linux 8, 9 or 10 | DNF | firewalld | Docker's official Rocky Linux RPM repository |

Rocky Linux is supported as a first-class target, not treated as Debian. The playbook uses DNF and firewalld, keeps SELinux enforcing, installs the Docker SELinux policy, labels the persistent PostgreSQL secret for container access and uses a private SELinux relabel for the Nginx configuration mount. See [Docker's Rocky Linux installation guide](https://docs.docker.com/engine/install/rockylinux/).

### What Ansible does on the remote server

~~~mermaid
flowchart TD
    A["Your workstation\nAnsible + encrypted Vault"] -->|"SSH / sudo"| B["Remote VPS\nUbuntu / Debian / Rocky Linux"]
    B --> C["Detect OS and install prerequisites"]
    C --> D["Install Docker Engine + Compose"]
    D --> E["Configure host firewall\nSSH from your IP + HTTPS 443"]
    E --> F["Checkout selected bot revision"]
    F --> G["Create or preserve DB password secret"]
    G --> H["Render protected .env"]
    H --> I["Validate Compose configuration"]
    I --> J["Start PostgreSQL + Redis"]
    J --> K["Run Alembic migrations"]
    K --> L["Build and start services"]
    L --> M["Bot + worker + Nginx HTTPS"]
    M --> N["Check health and print service status"]
~~~

The deployment starts the following services:

- **PostgreSQL 17** — persistent articles, editorial drafts, source state and publication history.
- **Redis 7** — AOF-persisted shared FSM state for webhook mode.
- **Telegram bot** — one webhook replica by default, a conservative starting point for a 4 GB VPS.
- **Ingestion worker** — one dedicated process for scheduled MRC/RSS fetching and persistence.
- **Nginx** — the only public application ingress, listening on HTTPS TCP 443 and forwarding webhook traffic to the bot over the private Docker network.

Ansible runs Alembic migrations after PostgreSQL is healthy and before it starts the bot and worker. The bot, database and Redis ports are not published to the public host interface.

### Prepare the deployment from your workstation

Ansible runs on your workstation or administration machine. It connects to the VPS over SSH; you do not need to install Ansible on the remote server.

~~~bash
# Install Ansible Core 2.16+ (Ubuntu/Debian control machine)
sudo apt update
sudo apt install -y ansible-core git

# Get the repository and enter the deployment directory
git clone https://github.com/FilatovEgor/Telegram_news_bot.git
cd Telegram_news_bot/ansible

# Create your private inventory
cp inventory/hosts.ini.example inventory/hosts.ini
~~~

Edit inventory/hosts.ini with your server's public IPv4 address and SSH user:

~~~ini
[bot]
telegram-news-vps ansible_host=YOUR_VPS_IPV4 ansible_user=YOUR_SSH_USER ansible_become=true
~~~

Keep SSH host-key checking enabled. Verify the server fingerprint before accepting it.

### Store credentials safely with Ansible Vault

Create and encrypt your local configuration:

~~~bash
mkdir -p inventory/group_vars/bot
cp inventory/group_vars/bot/vault.yml.example inventory/group_vars/bot/vault.yml
ansible-vault encrypt inventory/group_vars/bot/vault.yml
ansible-vault edit inventory/group_vars/bot/vault.yml
~~~

Enter the Telegram bot token, OpenAI API key, administrator IDs, publication channel IDs, the VPS public IPv4 address and your own SSH source IP/CIDR. The real Vault file and inventory are excluded from Git. Never paste tokens, keys or passwords into chat or commit them to the repository.

### Check first, then deploy

~~~bash
# Verify Ansible can reach the server
ansible bot -m ping --ask-vault-pass

# Check playbook syntax without changing the VPS
ansible-playbook deploy.yml --syntax-check

# Provision and deploy
ansible-playbook deploy.yml --ask-vault-pass --ask-become-pass
~~~

If your SSH account has passwordless sudo, omit --ask-become-pass.

For a reproducible release, pin the playbook to a reviewed commit instead of deploying a moving branch:

~~~bash
ansible-playbook deploy.yml --ask-vault-pass --ask-become-pass \
  -e bot_git_version=REVIEWED_COMMIT_SHA
~~~

### Understand the important safety decisions

- **SSH lockout prevention:** set ssh_allowed_cidr to your current public IP/CIDR before running. The playbook restricts host SSH access to that source. Keep provider console access available during the first run.
- **Two firewall layers:** Ansible configures UFW on Ubuntu/Debian or firewalld on Rocky. Configure the VPS provider firewall separately: allow TCP 22 only from your IP and TCP 443 from the internet. Do not expose 80, 8080, 5432 or 6379.

#### What does `ssh_allowed_cidr` mean?

`ssh_allowed_cidr` is the public source IP address or IP range that is allowed to connect to the VPS over SSH (TCP port 22). It is a firewall allowlist, not the VPS address.

For a single administration computer, use its current public IPv4 address followed by `/32`:

```yaml
ssh_allowed_cidr: "203.0.113.45/32"
```

Replace the example address with your own public IP. The `/32` suffix means exactly one IPv4 address. A wider range such as `203.0.113.0/24` allows every address in that subnet; avoid broad ranges unless they are genuinely required. In particular, `0.0.0.0/0` allows SSH from anywhere and is not recommended.

To find the correct value, use the computer and network from which you will administer the VPS and check its public IP with a trusted IP-check service, or run:

```bash
curl -4 https://ifconfig.me
```

Append `/32` to the returned IPv4 address. If you connect through a VPN, use the VPN's public exit IP. If your ISP changes your public IP, update `ssh_allowed_cidr` and both firewall allowlists before the next connection.

Apply the same restriction in **both** places:

1. The DigitalOcean Cloud Firewall (or your VPS provider's firewall): allow TCP 22 only from your administration IP/CIDR.
2. The VPS host firewall: the Ansible playbook applies `ssh_allowed_cidr` through UFW on Ubuntu/Debian or firewalld on Rocky Linux.

Keep provider-console access available while applying the restriction so you can recover if the allowlist is incorrect. HTTPS TCP 443 remains publicly reachable for Telegram's webhook; restricting SSH does not mean restricting webhook traffic.
- **Persistent database password:** on a fresh database volume Ansible generates the PostgreSQL password once and saves it in /opt/telegram-news-bot/secrets/postgres_password.txt. On an existing database, supply its exact current password in Vault as postgres_password before the first run. Replacing the file alone does not rotate a password already stored in PostgreSQL.
- **Persistent data:** the playbook preserves Docker named volumes and the password file on redeploy. Never use docker compose down -v for a normal update.
- **Human-controlled publishing:** deployment does not publish news or approve drafts. The Telegram editorial workflow still requires administrator review and explicit confirmation.

The default is **one bot replica + one ingestion worker**. Increase replicas only after measuring memory and load; the VPS still needs capacity for PostgreSQL, Redis, Nginx, the bot and worker.

For the full walkthrough, including Rocky Linux SELinux behavior, exact service checks, logs, updates and troubleshooting, see the [Ansible deployment guide](ansible/README.md). For backups and recovery, see [Operations](docs/OPERATIONS.md).

## Read-only remote VPS diagnostics agent

The optional `ops_agent` provides a narrowly scoped diagnostics interface for an already deployed VPS. It runs on demand over the existing SSH connection as a dedicated locked `ops-agent` account. It is not a daemon, does not open another network port and does not provide a general-purpose remote shell.

### Architecture

```text
MCP client / ChatGPT
        |
        | separately configured authenticated SSH-to-MCP bridge
        v
Dedicated SSH key (forced command; no shell, PTY or forwarding)
        |
        | existing SSH :22, restricted by firewall
        v
VPS: ops-agent -> ops-agent-mcp
        |                    |
        | read-only host     | one narrowly scoped sudo helper
        | diagnostics        v
        |              root-owned Docker helper
        |                    |
        v                    v
   /proc, disk,       fixed Compose project:
   systemd            /opt/telegram-news-bot
```

### Available diagnostics

| MCP tool | What it reports | Guardrails |
|---|---|---|
| `host_summary` | Hostname, uptime, load, memory and root filesystem usage | No process list, network addresses, mounts or environment |
| `service_status` | Active/inactive status of selected host services | Fixed allowlist: Docker, Nginx, SSH and firewall units |
| `compose_status` | Docker Compose service status | Fixed project path; no container inspection or environment output |
| `compose_logs` | Recent bot, worker and proxy logs | Only those three services; bounded to 100 lines, output capped and common secret patterns redacted |

PostgreSQL and Redis logs are excluded. The agent cannot execute arbitrary commands, read arbitrary files or environment variables, enter containers, restart services, run migrations, deploy code, change firewall rules or rotate credentials. It is not a remote-control agent.

### Security and integration boundary

- The dedicated account is locked and is not a member of the Docker group.
- Its SSH key uses a forced command and disables PTY, TCP/agent/X11 forwarding.
- The only privileged action is a root-owned argument-validating helper with one sudoers entry. It runs only fixed `docker compose ps` or bounded `docker compose logs` commands in the deployment directory.
- The agent does not read `.env`, database passwords, webhook secrets, Telegram tokens, OpenAI keys or container environment variables.
- No public relay or additional inbound port is created. Existing SSH access and firewall restrictions remain in force.

**Installing this agent does not automatically connect ChatGPT to the VPS.** A compatible MCP client or authenticated SSH-to-MCP gateway must be configured separately to launch the forced SSH command and bridge its stdio protocol. Keep the gateway's private key on that gateway host; never commit or share it.

### Install, update and remove

Run these commands from the Ansible control machine after deploying the bot. Supply a dedicated gateway public key (not a human administrator key):

```bash
cd Telegram_news_bot/ansible

# Validate the playbook without changing the VPS
ansible-playbook ops-agent.yml --syntax-check

# Install the restricted diagnostics account and agent
ansible-playbook ops-agent.yml --ask-become-pass \\
  -e '{"ops_agent_authorized_keys":["ssh-ed25519 AAAA... gateway-key-comment"]}'

# Update the installed agent by reapplying the playbook
ansible-playbook ops-agent.yml --ask-become-pass \\
  -e '{"ops_agent_authorized_keys":["ssh-ed25519 AAAA... gateway-key-comment"]}'

# Remove the account, keys, sudoers policy and installed files
ansible-playbook ops-agent.yml --ask-become-pass -e ops_agent_state=absent
```

For the SSH stdio protocol, multiple gateway keys, verification and the complete threat model, see [Remote management: read-only VPS diagnostics agent](docs/REMOTE_MANAGEMENT.md).

This first phase is diagnostics-only. Any future restart, deployment or migration capability must be implemented separately with explicit per-operation approval and audit records. No VPS is changed merely by adding this repository feature.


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
- The included IP-only webhook stack uses a self-signed certificate and registers the public certificate with Telegram. For a domain, terminate HTTPS with a certificate trusted by Telegram (for example, Let's Encrypt) at a reverse proxy that can reach the bot on the same Docker network. The proxy forwards `POST /telegram/webhook` to `bot:8080`; port 8080 stays private and must not be published to the internet.

### Domain-based HTTPS: what “shares the bot's Docker network” means

The bot listens on port **8080 inside Docker**. The domain's DNS record points to your VPS, and your reverse proxy listens publicly on **443**, terminates TLS using a publicly trusted certificate, then forwards the original webhook path to the bot over a private Docker network:

```text
Telegram
   | HTTPS :443 (bot.example.com; trusted certificate)
   v
Reverse proxy (Nginx / Traefik / Caddy)
   | private Docker network: http://bot:8080
   v
Telegram News Bot (/telegram/webhook)
```

“Shares the Docker network” means the proxy container and bot container are attached to at least one common Docker network. On that network, the proxy can resolve the Compose service name **bot** and connect to port **8080**. The proxy does not need the bot's host port published. Do not use `localhost:8080` from the proxy container: that points back to the proxy container itself.

**Example: Nginx in the same Compose project**

This is a minimal single-bot example. Add a proxy service in a Compose override file that is used together with the bot's webhook overlays. Because both services use the same Compose project, they join its default network automatically.

Set the domain and webhook options in `.env`:

```dotenv
WEBHOOK_BASE_URL=https://bot.example.com
WEBHOOK_SECRET_TOKEN=
DROP_PENDING_UPDATES=false
```

Point the domain's **A record** at the VPS public IPv4 (and configure an AAAA record only if IPv6 is actually working). Obtain a trusted certificate for `bot.example.com` on the host, for example with Certbot. Then create `docker-compose.domain-proxy.yml`:

```yaml
services:
  proxy:
    image: nginx:alpine
    restart: unless-stopped
    ports:
      - "443:443"
    volumes:
      - ./deploy/domain-proxy/nginx.conf:/etc/nginx/conf.d/default.conf:ro
      - /etc/letsencrypt/live/bot.example.com/fullchain.pem:/etc/nginx/certs/fullchain.pem:ro
      - /etc/letsencrypt/live/bot.example.com/privkey.pem:/etc/nginx/certs/privkey.pem:ro
    networks:
      - default
```

Create `deploy/domain-proxy/nginx.conf`:

```nginx
server {
    listen 443 ssl;
    server_name bot.example.com;

    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;

    location = /telegram/webhook {
        proxy_pass http://bot:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Telegram-Bot-Api-Secret-Token $http_x_telegram_bot_api_secret_token;
    }

    location / {
        return 404;
    }
}
```

The proxy forwards Telegram's secret-token header unchanged; the bot validates it. Keep the webhook secret in the persistent `webhook_secret` volume (leave `WEBHOOK_SECRET_TOKEN` blank to let the stack generate it). The example mounts the host's certificate files read-only; ensure the proxy container can read them and recreate/reload the proxy after certificate renewal.

Run migrations once, then start the webhook stack and proxy using the **same Compose project and file list**:

```bash
docker compose up -d db
docker compose --profile migration run --rm migrate

docker compose \\
  -f docker-compose.yml \\
  -f docker-compose.redis.yml \\
  -f docker-compose.webhook.yml \\
  -f docker-compose.worker.yml \\
  -f docker-compose.domain-proxy.yml \\
  up --build -d --scale bot=1 --scale worker=1
```

For this example, only the proxy publishes port **443**. Do not publish bot port **8080**, PostgreSQL **5432**, or Redis **6379**. Open inbound TCP 443 in both the cloud and host firewalls; keep SSH restricted to your administration IP.

**If your proxy runs in a separate Compose project or container:** create a user-defined external network once (for example, `docker network create bot-edge`), attach the bot service to it with a Compose override, and attach the proxy service to that same external network. The proxy must then target `http://bot:8080` (or the configured bot service/network alias). Merely running the proxy on the same VPS is not enough; containers on separate, unconnected networks cannot resolve or reach one another by Compose service name.

**Scaling note:** the Nginx example above is intentionally for one bot container. If you set `--scale bot=3`, use a reverse proxy/load balancer with Docker-aware service discovery or explicitly configured dynamic upstream discovery so it distributes requests across all bot replicas. A static `proxy_pass`/upstream resolved only when Nginx starts may keep targeting one replica. Keep the proxy's backend connection private and preserve the webhook path and secret-token header.

For the complete multi-instance command and the included IP-only TLS alternative, see the [deployment guide](docs/DEPLOYMENT.md#7-multi-instance-deployment-with-a-domain).
- PostgreSQL advisory locks serialize ingestion work; they do not make long polling safe to scale.
- A Telegram send and a PostgreSQL commit cannot form one atomic transaction. SENDING/UNKNOWN publication states are deliberately conservative and require an operator to check the destination channel before intervention.
