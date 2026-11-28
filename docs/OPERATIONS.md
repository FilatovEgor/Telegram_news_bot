# Operations runbook

Routine checks, safe redeployments, backups, restore and common failure diagnosis. Commands assume execution from the repository directory. For multi-file Compose deployments, always use the exact same overlay list used to start the stack.

## 1. Routine health checks

Single-instance:

~~~bash
docker compose ps
docker compose logs --tail=100 bot db
~~~

IP-TLS multi-instance:

~~~bash
docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml ps

docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml logs --tail=100 proxy bot worker db redis
~~~

Check that PostgreSQL and Redis are healthy; bot, worker and proxy pass healthchecks; startup logs show successful PostgreSQL and Telegram getMe checks; there are no restart loops, authentication failures, connection-pool exhaustion or source retry storms. Use /sources in Telegram to inspect source status, last attempt and warnings. In webhook mode, Telegram getWebhookInfo should show the expected URL, custom certificate in IP-TLS mode and no recent delivery error.

Do not expose database, Redis or webhook port 8080 publicly. In the included IP-TLS stack, Nginx is the only service publishing port 443.

## 2. Editorial operations

Send /start to open the NEWS OPS control deck. Use it for incoming articles, AI draft generation, RU/EN review, approval, preview, explicit publish confirmation and audit history.

Useful admin commands:
- /load — request guarded manual ingestion.
- /sources — inspect source health and latest ingestion runs.
- /drafts — list discovered articles available for drafting.
- /draft ARTICLE_UUID — generate an AI draft.
- /review and /review en — list Russian and English drafts awaiting review.
- /history ARTICLE_UUID — inspect append-only action history.
- /translate ARTICLE_UUID en — create an English translation from an approved Russian editorial package.

Slash commands are a fallback; the button-driven control deck is the normal workflow. All moderation actions require an administrator ID configured in ADMIN_IDS.

## 3. Safe release procedure

1. Back up PostgreSQL and preserve the password secret.
2. Fetch and inspect the release commit.
3. Build the new image.
4. Start PostgreSQL if needed.
5. Run Alembic migrations once.
6. Recreate bot and worker using the deployment's original Compose overlay list.
7. Check container health, logs, source telemetry and Telegram webhook status.
8. Keep the pre-upgrade backup until the new version is verified.

Base single-instance example:

~~~bash
docker compose build
docker compose up -d db
docker compose --profile migration run --rm migrate
docker compose up -d --force-recreate bot
docker compose ps
docker compose logs --tail=200 bot
~~~

The application container does not run Alembic automatically. Do not run migration commands concurrently from multiple operators.

## 4. PostgreSQL backup

Create a private backup directory:

~~~bash
mkdir -p backups
chmod 700 backups
~~~

Create a compressed custom-format dump:

~~~bash
backup_file="backups/newsbot-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup_file"
chmod 600 "$backup_file"
~~~

The dump contains application data, not the PostgreSQL password file, Redis AOF, webhook token or TLS private key. Back up required secrets and volumes separately and securely. Do not commit backup artifacts.

For multi-instance stacks, invoke the backup command with the same Compose overlays as the running deployment.

## 5. Restore PostgreSQL

**Restore overwrites data in the target database.** Stop bot and worker processes first, confirm the target database and backup, and make a second copy of the current database before proceeding.

For the default database name/user (newsbot), stream the dump into PostgreSQL:

~~~bash
cat backups/newsbot-YYYYMMDDTHHMMSSZ.dump | docker compose exec -T db pg_restore -U newsbot -d newsbot --clean --if-exists --no-owner
~~~

Replace the filename with the actual backup. For custom database/user names, adjust the command. After restore, start app services, inspect logs and /sources, verify representative records and confirm editorial state/publication history before resuming publishing. Do not restore an old dump over a live production database without a maintenance window.

## 6. Preserve and recover secrets

### PostgreSQL password

The host file secrets/postgres_password.txt is the password source for PostgreSQL, bot, migration and worker containers. Keep it across restarts and redeployments. Back it up encrypted or in an approved secret manager, separately from the repository.

Compose file-backed secrets are read-only bind mounts. The current non-root app container must be able to read the file; the deployment guide explains why the private directory is mode 700 and the file mode is 644. Do not tighten permissions to 600 without first configuring and testing container UID/GID access.

For an existing database, the file must contain the password currently stored in PostgreSQL. Replacing the file alone does not rotate the database password. If the file is lost, recover it from secure backup; if no copy exists, perform a planned database password reset and update the secret file and dependent services together.

### Webhook token and TLS certificate

The webhook token is stored in the persistent webhook_secret volume. The IP-TLS public certificate and private key are stored in webhook_public_cert and webhook_private_key volumes. Preserve these volumes during normal redeployments. Do not use docker compose down -v.

The TLS private key is mounted only into Nginx. If the VPS IP changes, follow the certificate replacement procedure in [Deployment](DEPLOYMENT.md#replace-the-certificate-after-an-ip-change).

## 7. Troubleshooting

### Compose says the secret file is missing
- Run Compose from the repository root.
- Confirm secrets/postgres_password.txt exists.
- Confirm the top-level Compose secret still points to ./secrets/postgres_password.txt.
- Do not commit the file or place it inside the Docker build context.

### Bot, migration or worker cannot read the password file
- Confirm POSTGRES_PASSWORD_FILE=/run/secrets/postgres_password is set inside the container.
- Confirm the service has the postgres_password secret in its Compose definition.
- Confirm the host file is readable by the container's non-root process. The documented 644 mode is intentional; a root-owned 600 file may be unreadable.
- Check file path and directory permissions without printing the secret value.

### PostgreSQL starts, but the app reports password authentication failed
- The secret file may not match the password already stored in the existing PostgreSQL volume.
- POSTGRES_PASSWORD_FILE initializes a new database; it does not alter an existing role password.
- Restore the correct secret file or perform a deliberate role-password rotation. Do not repeatedly regenerate the secret.

### Alembic reports connection refused or authentication failure
- Check docker compose ps and wait for the database healthcheck.
- Confirm DATABASE_URL host is db from inside Compose, not localhost.
- Confirm app and PostgreSQL use the same persistent password file.
- Run the migration service with the base Compose file from the project directory.

### Bot starts but ingestion fails
- Use /sources to inspect source health, last attempt and warnings.
- Confirm outbound HTTPS and DNS from the host.
- Check RSS feed URLs and MRC availability.
- Review HTTP timeout, retry and request-spacing settings before increasing concurrency.
- Source failures are recorded independently and should not prevent Telegram polling from starting.

### AI draft generation fails
- Confirm AI_PROVIDER=openai, OPENAI_API_KEY and the configured model ID.
- Check provider quota/billing and network access.
- Review timeout, retry and token budget settings.
- Validation warnings do not prove a source is false; successful validation does not prove it is true. Human review remains mandatory.

### Webhook does not receive updates
- Confirm polling containers are stopped for this bot token.
- Verify WEBHOOK_BASE_URL or WEBHOOK_PUBLIC_IP and Telegram getWebhookInfo.
- Confirm public TCP 443 reaches Nginx and the bot is reachable over the private Compose network.
- Confirm /telegram/webhook is forwarded unchanged and the secret-token header is preserved.
- For IP-TLS, check the certificate SAN matches the VPS public IPv4 and has_custom_certificate is true.
- Do not publish port 8080 directly.

### Container restarts or PostgreSQL connections are exhausted
- Inspect logs and healthchecks before increasing limits.
- Calculate maximum SQLAlchemy pool capacity as (DB_POOL_SIZE + DB_MAX_OVERFLOW) × process count, plus transient advisory-lock connections and operational headroom.
- AI concurrency limits are process-local and multiply across replicas.
- A 4 GB VPS may need lower replica counts/concurrency and memory monitoring.

### Publishing outcome is UNKNOWN or remains SENDING
Do not blindly retry. Telegram may have accepted the post even if the client lost the response. Check the destination channel manually, then follow the repository's operational procedure before changing publication state. The guard intentionally favors avoiding duplicate posts over automatic retry.

## 8. Safe stop

Stop the single-instance stack:

~~~bash
docker compose down
~~~

Stop an IP-TLS stack with all overlays:

~~~bash
docker compose -f docker-compose.yml -f docker-compose.redis.yml -f docker-compose.webhook.yml -f docker-compose.worker.yml -f docker-compose.ip-tls.yml down
~~~

These commands preserve named volumes. Do not use -v or manually remove volumes unless performing a deliberate, verified data-retirement operation.

## Related guides

- [Deployment guide](DEPLOYMENT.md)
- [Configuration reference](CONFIGURATION.md)
- [README](../README.md)
