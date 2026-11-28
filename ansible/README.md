# Automated VPS deployment with Ansible

This playbook provisions a remote Linux server and deploys the Telegram News Bot using the repository's IP-only HTTPS webhook Compose stack.

| Remote operating system | Package manager | Host firewall | Docker installation |
|---|---|---|---|
| Ubuntu (maintained releases) | APT | UFW | Docker official APT repository |
| Debian (maintained releases) | APT | UFW | Docker official APT repository |
| Rocky Linux 8, 9 or 10 | DNF | firewalld | Docker official Rocky Linux RPM repository |

Rocky Linux keeps SELinux enabled. The playbook installs Docker's SELinux policy, labels the persistent PostgreSQL secret for container access, and the IP-TLS Compose overlay uses a private :Z relabel for the Nginx configuration bind mount.

## What happens during deployment?

~~~mermaid
flowchart TD
    A["Your workstation\nAnsible + encrypted Vault"] -->|"SSH / sudo"| B["Remote VPS\nUbuntu, Debian or Rocky Linux"]
    B --> C["Install OS prerequisites"]
    C --> D["Install Docker Engine + Compose"]
    D --> E["Configure host firewall\nSSH from your IP + HTTPS 443"]
    E --> F["Checkout reviewed bot revision"]
    F --> G["Create or preserve persistent DB secret"]
    G --> H["Render protected .env"]
    H --> I["Validate Compose configuration"]
    I --> J["Start PostgreSQL + Redis"]
    J --> K["Run Alembic migrations"]
    K --> L["Build and start application"]
    L --> M["Bot + ingestion worker + Nginx HTTPS"]
    M --> N["Check proxy health + print service status"]
~~~

The playbook starts PostgreSQL 17 with persistent storage, Redis 7 with AOF, one webhook bot replica by default, one dedicated ingestion worker, and Nginx on public TCP 443 with the IP-TLS certificate registered with Telegram.

It applies Alembic migrations before starting the application. It does not connect to your DigitalOcean account, configure a DigitalOcean Cloud Firewall, create Telegram credentials, make backups, or send messages to a channel on your behalf.

> **Fresh installation vs existing database:** On a fresh database volume, Ansible generates a strong PostgreSQL password once and stores it in the server's secrets/postgres_password.txt. For an already initialized database, add its exact current password to the encrypted Vault as postgres_password before the first deployment. Never replace the password file with a new value for an existing database; the PostgreSQL image does not rotate credentials merely because that file changed.

## 1. Prepare the Ansible control machine

Install Ansible Core 2.16 or newer and Git on your workstation (the machine from which you administer the VPS).

Ubuntu/Debian control machine:

~~~bash
sudo apt update
sudo apt install -y ansible-core git
~~~

Other control operating systems can install Ansible using their supported package manager or Python environment. The remote host does not need Ansible installed.

Clone this repository locally and enter its Ansible directory:

~~~bash
git clone https://github.com/FilatovEgor/Telegram_news_bot.git
cd Telegram_news_bot/ansible
~~~

## 2. Configure the target server

Copy the inventory example:

~~~bash
cp inventory/hosts.ini.example inventory/hosts.ini
~~~

Edit inventory/hosts.ini:

~~~ini
[bot]
telegram-news-vps ansible_host=YOUR_VPS_IPV4 ansible_user=YOUR_SSH_USER ansible_become=true
~~~

Use a remote account that can run sudo. Keep SSH host-key checking enabled: connect to the server once, verify its host key fingerprint through your provider or trusted channel, and accept it before running Ansible.

The playbook supports Ubuntu, Debian and Rocky Linux. It detects the distribution from Ansible facts and selects the corresponding package manager and firewall automatically.

## 3. Put credentials in Ansible Vault

Create the local Vault file:

~~~bash
mkdir -p inventory/group_vars/bot
cp inventory/group_vars/bot/vault.yml.example inventory/group_vars/bot/vault.yml
ansible-vault encrypt inventory/group_vars/bot/vault.yml
ansible-vault edit inventory/group_vars/bot/vault.yml
~~~

Fill in the real values:
- telegram_bot_token — token from BotFather.
- openai_api_key — API key used for editorial drafts and translation.
- admin_ids — numeric Telegram administrator IDs.
- publish_channel_id — destination channel ID; set the English channel ID if used.
- webhook_public_ip — the VPS public IPv4 address used by the IP-only TLS webhook.
- ssh_allowed_cidr — your public SSH source IP/CIDR, for example 198.51.100.25/32.

Do not commit the real vault.yml. It is ignored by Git. Never put secrets in hosts.ini, command-line extra variables, or chat messages.

For an existing PostgreSQL data directory, add postgres_password to the Vault with the exact current database password. On a new installation, omit it and Ansible generates the password once on the VPS. The secret file is not printed by the playbook.

## 4. Check access before changing the server

First verify SSH connectivity:

~~~bash
ansible bot -m ping --ask-vault-pass
ansible-playbook deploy.yml --syntax-check
~~~

Review these values before the first actual run:
- The inventory IP and SSH username point to the intended VPS.
- ssh_allowed_cidr is your current public IP/CIDR, not the example address.
- webhook_public_ip is the server's actual public IPv4 address.
- Telegram and OpenAI credentials are real values stored in Vault.
- The VPS is a fresh host or its existing PostgreSQL password has been supplied correctly.

**Firewall lockout warning:** the playbook configures the host firewall and restricts SSH to ssh_allowed_cidr. If you enter the wrong IP/CIDR, your current SSH session may be the last one. Keep provider console access available during the first run.

## 5. Run the deployment

~~~bash
ansible-playbook deploy.yml --ask-vault-pass --ask-become-pass
~~~

If the SSH account has passwordless sudo, omit --ask-become-pass.

To deploy a specific reviewed commit rather than whatever develop points to at execution time:

~~~bash
ansible-playbook deploy.yml --ask-vault-pass --ask-become-pass \
  -e bot_git_version=REVIEWED_COMMIT_SHA
~~~

The playbook is repeatable. It preserves the PostgreSQL password file and Docker named volumes across later runs. It checks out the selected revision, validates Compose, starts the database services, applies migrations and reconciles the application stack.

## 6. Firewall and network boundaries

The host firewall is configured by Ansible:
- SSH TCP port (22 by default) only from ssh_allowed_cidr.
- HTTPS TCP 443 for Telegram webhook delivery.
- No inbound rules for bot TCP 8080, PostgreSQL TCP 5432 or Redis TCP 6379.

The playbook uses UFW on Ubuntu/Debian and firewalld on Rocky Linux. It does not configure the cloud-provider firewall. Configure the provider firewall separately:

| Port | Source | Purpose |
|---|---|---|
| TCP 22 | Your administrator IP/CIDR only | SSH administration |
| TCP 443 | Internet | Telegram HTTPS webhook |
| TCP 80 | Closed | Not needed by IP-TLS deployment |
| TCP 8080 | Closed publicly | Private bot webhook backend |
| TCP 5432 | Closed publicly | Private PostgreSQL |
| TCP 6379 | Closed publicly | Private Redis |

Docker-published ports can interact with host firewall filtering in ways that bypass ordinary UFW/firewalld rules. The provider firewall is therefore an important outer boundary. The Compose stack publishes only Nginx TCP 443; bot, PostgreSQL and Redis stay on private Docker networks.

## 7. Rocky Linux and SELinux notes

Rocky Linux is not treated as an Ubuntu/Debian variant. The playbook uses DNF and Docker's official Rocky Linux RPM repository, enables firewalld, and keeps SELinux enforcing.

It also:
- Installs container-selinux and SELinux policy utilities.
- Assigns a persistent container_file_t SELinux label to the host-backed PostgreSQL password file so containers can read the Compose secret.
- Uses Docker's :Z bind-mount option for the Nginx configuration in docker-compose.ip-tls.yml, giving that file a private container label.
- Does not disable SELinux.

Do not turn SELinux off to work around a volume permission issue. Inspect AVC denials and file labels instead. If you customize the Compose stack with additional host bind mounts, those mounts may also need an appropriate SELinux label (:Z for a private single-container mount or :z when intentionally shared by multiple containers).

## 8. Verify and operate

The playbook waits for PostgreSQL, runs migrations, starts the application and checks the proxy health endpoint. It prints the final Compose service status.

To inspect status manually:

~~~bash
cd /opt/telegram-news-bot
docker compose \
  -f docker-compose.yml \
  -f docker-compose.redis.yml \
  -f docker-compose.webhook.yml \
  -f docker-compose.worker.yml \
  -f docker-compose.ip-tls.yml ps
~~~

To inspect logs:

~~~bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.redis.yml \
  -f docker-compose.webhook.yml \
  -f docker-compose.worker.yml \
  -f docker-compose.ip-tls.yml logs --tail=100 bot worker proxy
~~~

The public health endpoint is https://YOUR_VPS_IPV4/healthz. The IP-only certificate is self-signed, so a browser warning is expected. For a manual TLS check use:

~~~bash
curl -k https://YOUR_VPS_IPV4/healthz
~~~

The Ansible health check runs from inside the proxy container and does not rely on the workstation trusting the self-signed certificate.

## 9. Update the bot safely

Review the target revision, then rerun the playbook with bot_git_version pinned to that commit. Database migrations run before the application stack is brought up.

Keep a PostgreSQL backup and a secure backup of secrets/postgres_password.txt before important upgrades. Do not remove persistent volumes during a routine update.

**Never run docker compose down -v** on a server whose database or Redis state must be preserved. That command removes named volumes, including persistent application data.

## Useful links

- [Main README deployment overview](../README.md#automated-vps-deployment-with-ansible)
- [General deployment guide](../docs/DEPLOYMENT.md)
- [Configuration reference](../docs/CONFIGURATION.md)
- [Operations and backup runbook](../docs/OPERATIONS.md)
- [Docker Engine installation on Rocky Linux](https://docs.docker.com/engine/install/rockylinux/)
