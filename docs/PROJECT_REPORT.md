# BloodBridge 3.0 — Software Construction and Development
## Problem
Manual donor searches and unreviewed public requests make blood coordination difficult. BloodBridge centralizes hospital-reviewed requests, location-based potential-volunteer filtering, scheduling, communications and separately confirmed collection records.

## Actors
Donor, requester, hospital staff, administrator. Donors report availability, pledge, book and communicate. Requesters submit and track requests and view available reported stock. Hospital staff manually verify requests, manage batches, approve appointments and confirm actual collections. Administrators authorize hospitals, review reports, moderate accounts and monitor analytics.

## Architecture
HTML/CSS/JS -> FastAPI REST -> validated business functions -> SQLite. OpenAPI/Swagger documents endpoints. Optional Google Maps JavaScript API is browser-loaded only when configured; Google Routes uses a private server key. External public pages are retrieved concurrently by HTTPX and parsed by BeautifulSoup. Authenticated server WebSocket sends notification count changes. Background expiry task and optional email worker run during application lifespan.

## State transitions
Request: pending -> verified/rejected; verified -> fulfilled after staff confirm all units; open -> cancelled/expired. Appointment: pending -> approved/rejected/cancelled/expired; approved -> completed only after scheduled time and actual staff collection confirmation, or cancelled/expired when request closes. Pledge and collected units remain separate. Database uniqueness prevents duplicate confirmed appointment records.

## Data
Existing users/hospitals/requests/responses/notifications/sessions/audit/email tables; new stock_batches, hospital_authorizations, appointments, donations, appointment_messages, reports. Identifiers and relationships are scoped by role and owning actor. Expiry and batch quantities are hospital-reported. No real patient identifiers or diagnosis should be entered.

## Construction requirement traceability
See the README's detailed matrix and modules. Async is used for I/O, not unnecessary computation. Matching uses exact self-reported group, availability and active accounts with Haversine straight-line distance within 30 km or city fallback, sorted by distance. Clinical eligibility is not determined by software. Web scraping is in scraper.py; optional Maps/Routes are additional external APIs. Core functionality is exposed in /docs.

## Viva points
- Why FastAPI? JSON endpoints, Pydantic validation, OpenAPI documentation and role-based API enforcement.
- Why distinct pledge, appointment and donation? They represent willingness, scheduled coordination and actual staff-confirmed collection, respectively.
- Why not automatically add a donation to stock? Clinical stock release and expiry are controlled by authorized staff; a received unit is not necessarily available inventory.
- Why WebSockets? Maintain an authenticated connection to send changes in notification counts; no need for the user to refresh manually.
- Why async? Overlap I/O waits without blocking unrelated requests; bounded tasks and timeouts protect resources.
- Why fallback? External service availability and credentials differ across environments. The local workflow remains usable.
- Which limitations remain? Manual hospital verification, no clinical decisions, optional external keys, local deployment and untested production scale. See README and TEST_RESULTS.txt.
