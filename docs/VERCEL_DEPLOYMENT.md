# BloodBridge on Vercel — academic demonstration

The original local application remains usable with SQLite and WebSockets.
The Vercel branch uses the same frontend, REST routes, role-based controls,
donor matching and hospital workflow. It requires a dedicated PostgreSQL database.
It is not a production medical service. Use synthetic test-only records.

## 1. Provision the database

Create a new PostgreSQL database with your preferred hosted provider (for example
Neon via Vercel Marketplace or directly from Neon), on an available free plan if
suitable. Choose a region near your service. Review plan terms/limits first.
Copy its TLS-enabled connection string for application usage. Do not put the URL
in a repository, screenshots, chat messages or browser-facing code.

## 2. Deploy the adapted branch

Import the repository into Vercel and deploy this branch (merge the review PR to
main if you want Vercel's default production branch to use the changes).
Select FastAPI, project root, and automatic build settings. The entrypoint is
main.py; requirements.txt installs the PostgreSQL driver. Do not run main.py as a
persistent Uvicorn process on Vercel. Configure these Environment Variables:

| Name | Value |
|---|---|
| DATABASE_URL | Your hosted PostgreSQL connection string |
| BLOODBRIDGE_SERVERLESS | true |
| REQUIRE_EMAIL_VERIFICATION | false |
| BASE_URL | Your actual HTTPS deployment URL |
| GOOGLE_MAPS_BROWSER_KEY | Optional new browser/referrer-restricted Maps key |
| GOOGLE_MAP_ID | DEMO_MAP_ID for testing |
| GOOGLE_ROUTES_SERVER_KEY | Optional separately restricted Routes key |

Leave SMTP variables unset. An empty map key leaves the OpenStreetMap fallback.
Restrict Google API keys to permitted APIs and domains; use quotas and do not reuse
a key you previously exposed. Configure Vercel deployment protection while testing.
If a first deploy is created on main rather than this branch, merge the PR or
choose this branch explicitly under Settings > Environments > Production > Branch
Tracking, or Create Deployment and the branch/commit.

The database is initialized on startup. Never deploy to an ephemeral SQLite file.
No old accounts are automatically imported into the new database; keep your
original local database and backups. Avoid transferring any real patient or donor
records to this demo.

## 3. Create the first administrator (no default credentials)

From a private PowerShell terminal in a local copy of this deployment branch,
run setup_windows.bat or install requirements.txt into .venv. Use a dedicated
external PostgreSQL connection URL that your computer can reach, not an
internal-only network URL. Enter it at the prompt (input masked on recent PowerShell):

```powershell
$secret = Read-Host "PostgreSQL URL" -AsSecureString
$env:DATABASE_URL = [System.Net.NetworkCredential]::new("", $secret).Password
.\.venv\Scripts\python.exe manage.py create-admin
Remove-Item Env:DATABASE_URL
Remove-Variable secret
```

Use a synthetic test administrator identity with a unique strong password. The
existing CLI creates the schema and account in the hosted database. Do not add
an anonymous admin-creation route.

## 4. Verify

- Open your actual HTTPS URL. Check homepage assets and /api/health
  (database=postgresql, serverless=true). Swagger: /docs.
- Sign in as test administrator, register a fictional hospital and staff member,
  register test donor/requester, verify a request, pledge, book a future
  appointment and record simulated confirmed collection after its time.
- Verify notification count and reopening the site from another device.
- Confirm records survive redeploys; test Maps only after configuring valid keys.

## Serverless design differences

- No persistent Python expiry or email workers in Vercel mode. Request-time
  maintenance runs at most every 30 seconds per active instance and the business
  operations still enforce deadlines. When no requests arrive, stored status may
  not update until the next access.
- Cloud notifications use authenticated HTTP polling (~15 seconds) instead of
  opening long-lived function invocations. The local version retains WebSockets.
- SMTP is deliberately disabled in serverless mode to avoid losing queued mail.
  No email verification/password reset in the demo. Use synthetic identities.
- Rate limits remain single-instance; cloud production would need shared limits,
  stronger identity and privacy controls, backups and operational monitoring.
- Deployment config, PostgreSQL service, actual maps, and cloud networking must
  be verified live after credentials are provisioned. Local checks do not prove
  Vercel runtime compatibility.

References:
https://vercel.com/docs/frameworks/backend/fastapi
https://vercel.com/docs/functions/runtimes/python
https://vercel.com/docs/git
https://vercel.com/docs/deployments
