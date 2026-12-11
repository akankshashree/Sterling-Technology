# Running Sterling AI Academy

## Health check
`https://<your-site>/health/` answers `{"status":"ok"}` when the site and database are up
and `{"status":"down"}` (HTTP 503) when not. Point a free uptime monitor (e.g. UptimeRobot)
at it; a 5-minute check also keeps the free Render instance from sleeping.

## Settings (Render > Environment)
| Name | Purpose |
|---|---|
| `BREVO_API_KEY`, `DEFAULT_FROM_EMAIL` | sending email |
| `FIELD_ENCRYPTION_KEY` | protects two-factor secrets; keep a copy, never change it |
| `ERROR_ALERT_EMAILS` | comma-separated emails told when the site hits a server error (max 10/hour) |
| `REQUIRE_EMAIL_VERIFICATION`, `REQUIRE_DIRECTOR_2FA` | enforce verification / two-factor |
| `DJANGO_ADMIN_URL` | private address of the Django admin, e.g. `staff-7k2/` |
| `TRUSTED_PROXY_COUNT` | 1 normally; 2 if Login History shows proxy addresses |

Open **System Status** in the sidebar to see how these are set and to send a test email.

## Uploaded files
Documents, bills and attachments are stored inside the database (table `core_storedfile`), so
they survive restarts and deploys and are covered by backups. The free Neon database holds
512 MB in total. System Status shows how much the files use and warns above 350 MB.

## Backups (GitHub Actions, free)
1. The repository must be **private**.
2. Repository > Settings > Secrets and variables > Actions > New repository secret:
   - `DATABASE_URL`: Neon's **direct** (not pooled) connection string.
   - `BACKUP_PASSPHRASE`: a long random phrase. Store it somewhere safe; no passphrase, no restore.
3. Actions > "Nightly database backup" > Run workflow, to test it once.
4. Each run keeps `sterling_<date>.dump.gpg` for 30 days (open the run > Artifacts).

### Restoring (try it on a NEW Neon branch or database first, never straight onto live data)
```
gpg --output backup.dump --decrypt sterling_2026-12-12_2030.dump.gpg
pg_restore --clean --if-exists --no-owner --dbname "<new database connection string>" backup.dump
```

## Tests
GitHub Actions runs the whole test suite on every push (Actions tab). In Render, set
Auto-Deploy to "After CI Checks Pass" so a failing change is never deployed.
