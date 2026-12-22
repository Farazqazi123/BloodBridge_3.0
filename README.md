# BloodBridge 3.0 — Hospital-reviewed blood donation coordination

A separate upgrade of BloodBridge 2.0 for Software Construction & Development. Built with HTML/CSS/JavaScript, FastAPI, SQLite, HTTPX, BeautifulSoup and WebSockets. New installations contain no preloaded accounts or hospitals.

**Academic/local application only.** Do not enter real patient details or use it to coordinate real emergencies without institutional approval, appropriate privacy/security/clinical review and reliable operations. Contact medical facilities directly for urgent care. Availability and blood group are volunteer filters, not medical eligibility or transfusion compatibility.

## 1. Run on Windows

1. Extract the ZIP to a new folder, keeping version 2.0 as a separate folder.
2. Stop v2 with Ctrl+C if it is using port 8000.
3. Double-click `setup_windows.bat`. Python 3.11 or 3.12 recommended; internet is needed to install dependencies.
4. Double-click `create_admin_windows.bat`. Choose your own admin name/email/password (12+ characters; typing is hidden).
5. Double-click `start_windows.bat`.
6. Open http://127.0.0.1:8000 ; interactive API docs: http://127.0.0.1:8000/docs .

Or open a VS Code terminal inside this folder and run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py create-admin
.\.venv\Scripts\python.exe main.py
```

No PowerShell activation is needed. Keep the server terminal open. If port 8000 is occupied, stop the other program or set `$env:PORT='8001'` before starting, and use that URL (adjust BASE_URL if using email).

The database `data/bloodbridge_v3.db` is created automatically. No v2 database is overwritten, copied or migrated. Re-register test users and onboard the test hospital in this new version. The ZIP contains no personal data or secrets.

## 2. New functionality and how to demonstrate it

| Feature | Screen | How it works |
|---|---|---|
| Hospital search | Find hospitals | Search participating facilities by name/city; location query sorts straight-line distances. Map can select the hospital for a new requester form. |
| Opt-in live location | Find hospitals | Start browser geolocation watch; current coordinates remain in the view. Donors may tick the separate option to save rounded coordinates every 30 seconds on location callbacks for matching. Stop clears the browser watch. Stop and clear additionally deletes saved donor coordinates. Navigation away stops the watch; the last saved approximate position stays until cleared. |
| Google Maps | Find hospitals | Optional JS API map with participating hospital markers and location marker, using a restricted browser key and map ID. Without a key, OpenStreetMap shows the selected hospital. |
| Road distance | Find hospitals | Explicit estimate request sends the current position and selected hospital destination to Google Routes via backend. Optional server key. Estimate is traffic-unaware, not emergency travel advice. |
| Blood inventory | Blood inventory | Authorized hospital staff add named stock batches, hospital-assigned expiry dates and reported units. Update units. Other signed-in users see aggregate positive, unexpired reported stock. This is not a reservation, crossmatch or automatic hospital inventory integration. |
| Appointments | Overview (donor) → Book appointment; Appointments (staff) | A matching available donor pledges, then requests a time within the request's open period. Assigned hospital approves/rejects. Either participant can cancel. Withdrawal, expiry or closure cancels/expires open appointments. |
| Messaging | Appointments → Messages | Only assigned hospital staff and the appointment's donor can communicate. In-app alert for a new message; only pending/approved conversations accept new messages. No medical or patient data. |
| Confirmed donation history | Appointments → Confirm collection; Confirmed donations | Authorized hospital staff record actual received units after the scheduled time and attest actual screening/collection. Unique appointment-linked record; updates request progress and last donation date atomically; cannot double-confirm. |
| Analytics | Administrator → Analytics | Counts active donors, availability, hospitals, requests, fulfilled requests and confirmed donation records; charts request status and group demand. |
| Live notifications | All signed-in dashboards | Authenticated WebSocket announces notification changes approximately every 2 seconds, updates unread count and prompts the user to view the inbox. Connection loss is indicated and retry attempted. Not a mobile push service. |
| Scheduled expiry | Server worker | Checks deadlines every 30 seconds while server is running. Pending appointment deadlines expire; open requests close after 48 hours. The previous on-access checks are also retained. |
| Moderation | Report button / Admin Reports | A requester/donor can flag a visible request. Administrator reviews reports and marks them resolved without automatic deletion. |
| Security / privacy | Account security | Password change and session revocation; single-process rate limits; optional email verification; self-deactivation clears location, retains transaction records and requires closing active requests/pledges. |
| Filter and review | Overview | Filter by hospital/request text, group or status. Structured approval, stock and collection dialogs instead of browser prompts. |
| Local backup | CLI | Run `python manage.py backup` inside environment to create a separate SQLite backup. Protect it as private; no automatic cloud backup/restore. |

### Complete classroom workflow

Use fictional/test identities only. A hospital administrator must independently authorize actual real-world participants.

- Create admin and sign in. Open **Hospital onboarding**: enter a clearly labelled test-only institution, approximate test coordinates, public test contact, a test authorization reference, and a staff account. Onboarding requires administrator attestation, not a live official database connection.
- Register a requester and a donor, with different unique emails. Choose a donor blood group and city. Enable availability and save. Test optional location or enter coordinates near the test hospital.
- Requester opens Find hospitals and selects Request blood here, or uses New request; fill group, units, non-identifying hospital reference, urgency. Pending requests are not visible to donors.
- Sign in as hospital staff. Approve with a review note and staff-confirmed urgency. Open Blood inventory and add a batch with a future expiry date. Stock is managed manually and separate from request completion.
- Donor opens Overview, pledges, then Book appointment. Choose a future time before the request expires (format is local time in browser; stored UTC). Staff opens Appointments and approves. Send a message from each permitted account.
- At or after the selected appointment time, staff can confirm collection only once. For coursework, simulate a test-only collection using the smallest test count and label it as test data. Never enter fictitious collections for real patients. If demonstrating quickly, choose an appointment a few minutes ahead, approve it, then wait for that time. Confirm actual test collection in the fictional workflow.
- **Do not record the same units twice.** The request's "Record other units received" action is for separately confirmed units not linked to an appointment. Use it only for other supplies. Stock quantities remain manually reported; a donation record does not establish that a unit is cleared for inventory or reserved for use.
- Sign in as donor for Confirmed donations and requester for request progress. Admin can view Analytics and Reports. Notifications appear without manual refresh when the server's WebSocket connection is active.

## 3. Google Maps configuration (optional)

You can run the entire local request and inventory workflow without Google credentials. For Google Maps, copy `.env.example` to `.env` in the project root. Configuration fields:

```dotenv
GOOGLE_MAPS_BROWSER_KEY=your_browser_restricted_key
GOOGLE_MAP_ID=DEMO_MAP_ID
GOOGLE_ROUTES_SERVER_KEY=your_separate_server_key
```

Enable Maps JavaScript API for the browser key. Restrict its referrers to your actual application origin (for example http://127.0.0.1:8000/* and http://localhost:8000/* for local testing), and restrict allowed APIs. The browser key is intentionally returned to the browser. Never place a server key there. For a real deployment, use your own map ID and configure a narrowly restricted Routes API server key. The app sends the origin only when the signed-in user explicitly presses Estimate road distance. Google can charge for API use; check limits and configure quotas/budget alerts before enabling. Routes calls are limited in this app per user but that is not a billing guarantee.

References:
- https://developers.google.com/maps/documentation/javascript/load-maps-js-api
- https://developers.google.com/maps/documentation/javascript/advanced-markers/add-marker
- https://developers.google.com/maps/documentation/routes/choose_fields-rm
- https://developers.google.com/maps/demo-key (eligibility and supported limits may vary)

Without the routes key, straight-line sorting and external Google directions link are still available. OpenStreetMap fallback has an interactive selected-hospital embed, not a multi-marker map. Browser geolocation requires permission and a secure context (localhost is normally supported). External map/network integrations are not required for local backend tests.

## 4. Optional email and PostgreSQL

Set SMTP_HOST, SMTP_PORT (587 STARTTLS or 465 TLS), SMTP_USER, SMTP_FROM, SMTP_PASSWORD, BASE_URL and REQUIRE_EMAIL_VERIFICATION=true in .env if using email. With verification required, users must verify before login. Restart after changing configuration. Actual SMTP delivery needs credentials and network access; email is not configured by default. Use resend verification or password recovery for verified accounts. Worker queue delivery is basic and not production-hardened.

SQLite is the tested default. Optional PostgreSQL adapter inherited from v2 is provided, but v3 has not been tested with a running PostgreSQL server. Install requirements-postgres.txt, create a separate database, set DATABASE_URL and initialize with manage.py init-db. No automatic schema migration or import from v2. Use SQLite for coursework.

## 5. Instructor requirements

| Requirement | Implementation |
|---|---|
| Modular programming | api.py, extra_api.py, models.py, database.py, services.py, operations.py, location.py, maps.py, realtime.py, limits.py, security.py, scraper.py, mail.py, config.py |
| Functions with meaningful names | matching_donors, book_appointment, complete_appointment, stock_summary, road_estimate, notifications_socket |
| Web scraping | BeautifulSoup parses limited public WHO HTML metadata; fixed URLs, robots evaluation, timeout, cache and reference-only fallback |
| Async | asyncio.gather concurrent scraping, async Google Routes network call, WebSocket handler, background expiry and optional email worker |
| API | FastAPI REST endpoints, Swagger, Browser Geolocation, optional Google Maps/Routes |
| Defensive programming | Pydantic validation, scoped authorization, database transactions, duplicate guards, request state checks, password hashing, expiry, rate limits, optional email verification, bounded network calls |
| Readable code | Separate business logic and UI helper modules; documentation and tests |
| Package manager | pip + venv; requirements.txt, optional PostgreSQL driver requirements |
| Tests | pytest, temporary SQLite DBs, FastAPI TestClient, mock external HTTP, WebSocket test |

## 6. Test and backup

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe manage.py backup
```

No medical data is needed to test the system. Results and limitations are in docs/TEST_RESULTS.txt. JavaScript source is included; no Node/npm build needed. Keep backups outside shared repositories and do not distribute them.

## 7. Honest limits

- Not a real hospital partnership, clinical eligibility or compatibility system, emergency dispatch service or public deployment. Independent human hospital review and actual screening are required.
- Inventory is manual facility-reported aggregate and expires conservatively at the reported date boundary. No blood reservations, component-level crossmatching or medical stock-release rules.
- Live position is opt-in and running only while the hospital map view is active. Approximate saved coordinates do not have an automatic freshness timestamp. No public donor-location map, turn-by-turn route overlay or automatic Google Places search.
- A real Maps/Routes key and internet are needed to verify live Google behavior. Mock route tests check request and response handling, not live travel results. Actual map UI/geolocation, SMTP delivery, and PostgreSQL integration have not been verified.
- External scraper obeys robots rules and may be reference-only. Tests use controlled HTML/HTTP; scraping does not find private information or certify hospitals.
- WebSocket notification changes are checked server-side approximately every 2s and only while connected; no external push notification service. Current single-process rate limiter and in-app background worker are for local use. Additional rate controls, HTTPS, durable workers/queues, backup/recovery, security/accessibility/usability tests and clinical oversight are needed before production.
- Account deactivation is not permanent record deletion. A formal data retention/deletion policy and responsible operator are necessary.

If your network requires a SOCKS proxy, install its optional HTTPX transport using `python -m pip install "httpx[socks]"` in the project environment. The scraper gracefully returns reference links when that transport is unavailable.

## Vercel deployment branch

See [docs/VERCEL_DEPLOYMENT.md](docs/VERCEL_DEPLOYMENT.md) for the Vercel setup,
hosted PostgreSQL, secure admin creation, testing instructions, and tradeoffs.
The Windows setup remains supported. The cloud mode uses request-driven expiry
and authenticated notification polling; it cannot use an ephemeral SQLite
database or the original continuous SMTP worker.
