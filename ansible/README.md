# Ansible deployment

This playbook provisions a fresh Ubuntu/Debian VPS and deploys the bot using the repository's **IP-only HTTPS webhook** Compose stack:

- Docker Engine + Compose plugin
- PostgreSQL 17 and a persistent password secret
- Redis 7 with AOF for shared FSM state
- One webhook bot replica by default (safe starting point for a 4 GB host)
- One dedicated ingestion worker
- Nginx reverse proxy on public TCP 443 with the IP-TLS certificate registered with Telegram

It applies Alembic migrations before starting the application. It does not configure a DigitalOcean Cloud Firewall, create Telegram credentials, or perform a database backup.

> This is intended for a fresh VPS and a new database volume. For an existing database, supply its **current** PostgreSQL password in the Ansible Vault as \`postgres_password\` before the first run. Never replace a password file for an initialized database with a newly generated value.

## 1. Prepare the control machine

Install Ansible Core (2.16 or newer) and Git. On Ubuntu/Debian:

\`\`\`bash
sudo apt update
sudo apt install -y ansible-core git
\`\`\`

Clone this repository on the machine from which you will administer the VPS.

## 2. Configure inventory

\`\`\`bash
cd ansible
cp inventory/hosts.ini.example inventory/hosts.ini
\`\`\`

Edit \`inventory/hosts.ini\` with the Droplet IPv4 address and a remote user that can use sudo. Keep SSH host-key checking enabled; verify and accept the host key before the first run.

## 3. Create encrypted credentials

\`\`\`bash
mkdir -p inventory/group_vars/bot
cp inventory/group_vars/bot/vault.yml.example inventory/group_vars/bot/vault.yml
ansible-vault encrypt inventory/group_vars/bot/vault.yml
\`\`\`

Replace the example values using:

\`\`\`bash
ansible-vault edit inventory/group_vars/bot/vault.yml
\`\`\`

Set:
- Telegram bot token
- OpenAI API key
- At least one numeric Telegram administrator ID
- The Russian/source-language channel ID (and English channel ID if used)
- The Droplet's public IPv4 address
- Your own public SSH source IP/CIDR, e.g. \`198.51.100.25/32\`

Do not commit the real \`vault.yml\`. It is ignored by Git. Never put secrets in inventory, command-line extra vars, or chat messages.

For an already initialized PostgreSQL data directory, add \`postgres_password\` to the vault with the exact current database password. On a new installation, omit it and Ansible generates the secret once on the VPS.

## 4. Check access and run

From the \`ansible/\` directory:

\`\`\`bash
ansible bot -m ping --ask-vault-pass
ansible-playbook deploy.yml --syntax-check
ansible-playbook deploy.yml --ask-vault-pass --ask-become-pass
\`\`\`

If the SSH user has passwordless sudo, omit \`--ask-become-pass\`. The playbook is intentionally explicit about the SSH source CIDR because it enables UFW; verify that value before running or you may lock out your SSH session.

To deploy a specific reviewed commit instead of the current \`develop\` branch:

\`\`\`bash
ansible-playbook deploy.yml --ask-vault-pass --ask-become-pass \\
  -e bot_git_version=<reviewed-commit-sha>
\`\`\`

The playbook is repeatable. It preserves the PostgreSQL password file and Docker named volumes across subsequent runs. It rebuilds and recreates services when the checked-out application or Compose configuration changes.

## 5. DigitalOcean Cloud Firewall

Configure the Cloud Firewall separately:
- TCP 22 only from the same administrator CIDR used by \`ssh_allowed_cidr\`
- TCP 443 from the internet for Telegram webhook delivery
- No public rules for TCP 80, 8080, 5432 or 6379

The playbook configures UFW on the host. Docker-published ports can interact with UFW filtering in ways that bypass ordinary UFW chains, so the DigitalOcean Cloud Firewall is an important outer boundary. The Compose stack publishes only proxy port 443; bot, PostgreSQL and Redis ports remain private.

## 6. Verify and operate

\`\`\`bash
cd /opt/telegram-news-bot
docker compose \\
  -f docker-compose.yml \\
  -f docker-compose.redis.yml \\
  -f docker-compose.webhook.yml \\
  -f docker-compose.worker.yml \\
  -f docker-compose.ip-tls.yml ps

docker compose \\
  -f docker-compose.yml \\
  -f docker-compose.redis.yml \\
  -f docker-compose.webhook.yml \\
  -f docker-compose.worker.yml \\
  -f docker-compose.ip-tls.yml logs --tail=100 bot worker proxy
\`\`\`

The public health endpoint is \`https://<DROPLET_IPV4>/healthz\`. The included IP-only certificate is self-signed; use the playbook's container health check or \`curl -k\` for a manual TLS check.

To update, review the target commit, then rerun the playbook with \`bot_git_version\` pinned to that commit. It validates Compose, starts the database services, applies migrations, and rolls the application stack forward.

**Never run \`docker compose down -v\`** on a server whose database or Redis state must be preserved. Back up PostgreSQL and securely back up the persistent PostgreSQL password file before maintenance.
