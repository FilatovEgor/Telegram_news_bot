# Read-only remote VPS diagnostics agent

The repository includes an optional, read-only MCP diagnostics process for a deployed Telegram News Bot VPS. It is installed on the VPS and started on demand over SSH using a dedicated forced-command key. It is not a background daemon and it does not open a new inbound port.

## Architecture and connection boundary

```text
ChatGPT / MCP client
        |
        | through a separately operated, authenticated SSH-to-MCP gateway
        v
Dedicated SSH key (forced command; no shell, PTY or forwarding)
        |
        | existing SSH ingress (TCP 22, restricted by your firewall)
        v
VPS: ops-agent user -> /usr/local/bin/ops-agent-mcp
        |                         |
        | read-only host data     | narrowly scoped sudo
        v                         v
   /proc, disk, systemd     root-owned Docker helper
                                   |
                                   v
                         fixed Compose project only
```

**Important integration boundary:** installing this agent does not automatically connect ChatGPT to the VPS. A compatible MCP gateway/client must be configured separately to launch the forced SSH command and bridge its stdio stream. The gateway must keep its SSH private key outside the repository and must not expose a generic SSH terminal. This repository does not install a public relay, register a ChatGPT connector, or open a new internet-facing port.

## Exposed tools

| Tool | Data returned | Restrictions |
|---|---|---|
| `host_summary` | Hostname, uptime, load average, memory totals and root filesystem usage | No process list, IP addresses, mounts or environment |
| `service_status` | Active/inactive state | Fixed allowlist: Docker, Nginx, SSH and host firewall units |
| `compose_status` | Compose service status | Fixed project path; no inspect/config/environment output |
| `compose_logs` | Recent application/proxy logs | Only bot, worker and proxy; maximum 100 lines; output capped and common credential patterns redacted |

PostgreSQL and Redis logs are intentionally excluded. There are no tools for shell execution, arbitrary commands, file reads, environment inspection, container exec, restarts, migrations, deployment, firewall changes or credential rotation.

## Security model

- A dedicated locked system account, `ops-agent`, owns no application files and is not in the Docker group.
- Each gateway public key is installed with a forced command and disables port forwarding, agent forwarding, X11 forwarding and PTY allocation.
- The agent accepts only a small JSON-RPC/MCP tool surface over stdio. Tool names, arguments, service names and log targets are allowlisted.
- The only privileged operation is a root-owned helper invoked through a single sudoers entry. The helper validates every argument and runs only fixed `docker compose ps` or bounded `docker compose logs` commands in `/opt/telegram-news-bot`.
- The helper never invokes a shell, accepts no arbitrary path, and does not expose Docker's socket to the agent account.
- The agent does not read `.env`, the PostgreSQL password file, webhook secrets, Telegram tokens, OpenAI keys or Docker container environment variables.
- SSH authentication and connection auditing remain the responsibility of the host's sshd and system logging. Treat application logs as operational data even after basic redaction.

This is a constrained diagnostics surface, not a substitute for OS patching, SSH hardening, cloud firewall rules, backups or host monitoring.

## Install

Run from the Ansible control machine after the bot deployment exists. Use a dedicated public key generated for the MCP gateway; keep its private half only on the gateway host.

```bash
cd Telegram_news_bot/ansible
ansible-playbook ops-agent.yml --syntax-check
ansible-playbook ops-agent.yml --ask-become-pass \
  -e '{"ops_agent_authorized_keys":["ssh-ed25519 AAAA... gateway-key-comment"]}'
```

The public key is not a secret, but it should be dedicated and revocable. Do not reuse a human administrator key. The playbook supports maintained Ubuntu/Debian and Rocky Linux 8, 9 and 10. It does not change firewall rules or create a new listening service.

For multiple gateway keys, provide the full list in inventory/group variables:

```yaml
ops_agent_authorized_keys:
  - "ssh-ed25519 AAAA... gateway-one"
  - "ssh-ed25519 AAAA... gateway-two"
```

The Compose project path is fixed to `/opt/telegram-news-bot`, matching the current deployment playbook.

## Verify through the restricted key

From the gateway machine, connect using the dedicated private key. The server will start the MCP process as the forced command; it will not provide an interactive shell:

```bash
ssh -T -i /secure/path/ops-agent_ed25519 ops-agent@YOUR_VPS
```

The connection expects newline-delimited JSON-RPC messages on stdin and writes JSON-RPC responses to stdout. Use an MCP-compatible SSH stdio bridge to perform the protocol handshake and invoke tools. Do not send shell commands as SSH command text.

## Update and remove

Re-run the same playbook to update the installed agent files:

```bash
ansible-playbook ops-agent.yml --ask-become-pass \
  -e '{"ops_agent_authorized_keys":["ssh-ed25519 AAAA... gateway-key-comment"]}'
```

To remove the account, keys, sudoers policy and installed files:

```bash
ansible-playbook ops-agent.yml --ask-become-pass -e ops_agent_state=absent
```

## Current scope and future phases

This first phase is diagnostics-only. Any future action such as restarting a container, deploying a revision or running migrations must be designed as a separate explicitly approved capability, with per-operation authorization and audit records. Do not add a generic command runner or add the agent user to the Docker group.

No VPS has been accessed or changed by creating this repository feature.
