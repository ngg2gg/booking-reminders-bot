# Booking Reminders Bot

**[Open live demo](https://ngg2gg.github.io/booking-reminders-bot/)** · [Try booking an appointment](https://ngg2gg.github.io/booking-reminders-bot/?page=book)

The public demo uses your browser’s timezone and saves sample bookings in this browser. Messages and calendar updates are simulated. Use Docker Compose below to run the full API, database and background workers.

**Slotwise is an appointment booking and reminder platform for salons, clinics, and tutors.** Clients can book, confirm, cancel, or reschedule from a private link. Staff get a weekly calendar, booking analytics, a service catalogue, and a delivery log.

![Slotwise dashboard with booking, revenue, customer and cancellation metrics](docs/screenshots/dashboard.jpg)

## Run the full stack locally

Install Docker with the Compose plugin. From the project root, run:

```sh
docker compose up -d --build --wait
```

| Open | What to try |
| --- | --- |
| [Admin dashboard](http://localhost:8080/) | View the Bloom Studio sample data. Open a booking from the weekly calendar. |
| [Public booking page](http://localhost:8080/book) | Select a service and an available time. Opt in to Telegram and WhatsApp. Save the private link, then confirm or reschedule. |
| [API schema](http://localhost:8080/api/openapi.json) | Inspect the FastAPI request and response schemas. |

The demo seeds a rolling sample schedule on its first launch and simulates every provider request. The **Reminders** screen shows due jobs, attempts, and outcomes. **Run due jobs** queues a Celery scan. Refresh to see the worker's results.

To observe the complete delivery sequence in a disposable demo database, run the smoke test. It speeds up the due times for its synthetic booking, then checks the results recorded by the running worker.

```sh
docker compose exec -T api python -m scripts.smoke
```

Stop the services with `docker compose down`. The PostgreSQL volume retains the bookings.

## Product capabilities

| Area | Behavior |
| --- | --- |
| Booking | A customer selects a service, chooses a free time, enters contact details, and gets a private management link that expires 30 days after the appointment. The service resource controls which appointments overlap. |
| Scheduling | Appointments use UTC instants in storage. Availability, the calendar, and reports use the business's IANA timezone. A business can share a staff member or room across multiple services. |
| Appointment lifecycle | Customers confirm, reschedule, or cancel. Staff mark finished appointments complete. A cancellation frees the slot, and a reschedule creates a fresh appointment revision. |
| Reminders | Consenting customers receive Telegram or WhatsApp reminders 24 hours and 1 hour before the appointment. A reminder is scheduled only if its cutoff is still ahead when the appointment is booked or moved. |
| Reviews | Completion queues one review request per opted-in channel after 30 minutes. In live mode the request uses the configured review URL. |
| Google Calendar | The worker creates or updates a private event on a business calendar and deletes the event when the booking is cancelled. Sync is one-way from Slotwise. |
| Reporting | Bookings and cancellations are counted by appointment date. Revenue sums completed appointment prices. Customers are counted by distinct email within the reporting period. |
| Admin | Staff can browse by date and status, manage appointments, inspect delivery attempts, and add or update service availability and pricing. |

## Architecture

```mermaid
flowchart LR
    Customer[Customer browser] --> Web["Nginx · React / TypeScript / Tailwind"]
    Staff[Staff browser] --> Web
    N8N["Optional n8n workflows"] --> Web
    Web --> API[FastAPI]
    API --> DB[("PostgreSQL · bookings, reservations, jobs")]
    API --> Redis[(Redis broker)]
    Beat[Celery Beat] --> Redis
    Redis --> Worker[Celery worker]
    Worker --> DB
    Worker --> Telegram[Telegram Bot API]
    Worker --> WhatsApp[WhatsApp Cloud API]
    Worker --> Google[Google Calendar API]
    Telegram -->|Private chat start webhook| Web
```

The API inserts each booking, 15-minute resource reservations, and its jobs in one transaction. A primary key on resource and slot prevents overlapping appointments even when clients submit at the same time. Rescheduling swaps the old reservation for the new one in the same transaction. A booking revision and a unique job key deduplicate each action by appointment, revision, job type, and channel.

Celery Beat scans every 15 seconds. PostgreSQL keeps the delivery state and retries across worker or broker restarts. Workers commit a claim before sending, then lock and check the current booking revision before contacting the provider.

```mermaid
flowchart TD
    Book["Book / move / cancel / complete"] --> TX["Commit booking, reservations and outbox changes"]
    TX --> Queued["Queued jobs with due timestamps"]
    Trigger["Celery Beat · admin action · optional n8n"] --> Claim
    Queued --> Claim["Claim due job and check current booking revision"]
    Claim -->|Stale or expired| Skipped[Skipped]
    Claim -->|Eligible| Send[Call provider or simulate]
    Send -->|Provider accepted| Sent[Sent]
    Send -->|Retryable rejection or connection error| Retry[Backoff, up to five attempts]
    Retry --> Queued
    Send -->|Permanent rejection or exhausted attempts| Failed[Failed]
    Send -->|Ambiguous messaging outcome| Unknown[Unknown]
```

**Delivery semantics.** A provider acceptance is recorded as `sent`. Read receipts are outside the scope of the dashboard. Explicit rate limits and connection failures retry with exponential backoff. A connection lost after a request may have reached Telegram or WhatsApp goes to `unknown` for operator investigation. This avoids an automatic duplicate after an ambiguous provider response. Calendar updates can safely retry against the deterministic appointment event ID.

## Live deployment

Copy [.env.example](.env.example) to `.env`. Set `DEMO_MODE=false`, `BUSINESS_NAME`, the business's IANA timezone, and the public HTTPS origin in `PUBLIC_URL`. Generate a unique URL-safe value for each app credential and the database password. Start the production deployment with a fresh database volume. Keep the database and broker on a private network and terminate TLS at a trusted reverse proxy. The Compose web listener binds to loopback by default.

```sh
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Use `ADMIN_TOKEN` to sign in. Add services in **Settings** before publishing the booking page. Enter the same resource name for services that share a provider, chair, or room. The booking window is 90 days and the sample operating schedule is Monday–Saturday, 09:00–18:00 in business time. Prices are in USD. Each deployment operates one business workspace.

| Integration | Setup |
| --- | --- |
| Telegram | Set the bot token, username, and a separate webhook secret. Register `PUBLIC_URL/api/webhooks/telegram` with `setWebhook`, passing the configured secret as `secret_token` and `["message"]` as `allowed_updates`. A customer clicks **Connect Telegram** on their private booking page and starts the bot to receive reminders. [Telegram Bot API](https://core.telegram.org/bots/api#setwebhook) |
| WhatsApp | Set the Cloud API token, phone-number ID, supported Graph API version, and approved templates. The reminder template takes three positional body variables in order: business name, local appointment date/time, and private booking URL. The review template takes business name and review URL. Use the approved locale in `WHATSAPP_TEMPLATE_LANGUAGE`. [WhatsApp Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview) |
| Google Calendar | Enable the Calendar API. Grant a service account event-writing access on a dedicated shared business calendar. Store its JSON credentials in the ignored `secrets/` directory, set `GOOGLE_SERVICE_ACCOUNT_FILE=/run/booking-secrets/google-service-account.json`, and set `GOOGLE_CALENDAR_ID`. The calendar event contains the business label and appointment time. [Google Calendar API](https://developers.google.com/workspace/calendar/api/guides/create-events) |
| Reviews | Set `REVIEW_URL` to the business's HTTPS review form. Mark a finished appointment **Completed** to enqueue a request. |

Protect and back up PostgreSQL, restrict access to the dashboard, and set a customer-data retention policy for the deployment. The app stores customer names, email addresses, and optional messaging contact data. Keep auth headers and provider credentials out of logs. The published demo access token belongs on localhost. The app is designed for appointment logistics. Use generic service names where appointment labels could contain sensitive information.

## n8n automations

| Workflow | Trigger | Output |
| --- | --- | --- |
| [Dispatch due jobs](n8n/dispatch-due-jobs.json) | Manual or every five minutes | Acknowledges one scan request and hands delivery off to the existing Celery worker. |
| [Weekly booking report](n8n/weekly-booking-report.json) | Manual or Mondays at 09:00 | Trailing seven days of booking totals, revenue, cancellations, customers, and time series. |

1. Set a random `AUTOMATION_TOKEN` of at least 32 characters and redeploy. This credential only authorizes the dispatch and analytics endpoints.
2. Import each JSON using **Import from File** in n8n. The sample URL works when the n8n container joins `booking-reminders-bot_default`. For a separate deployment, edit the URL to the platform's HTTPS origin.
3. Create an **HTTP Header Auth** credential with name `Authorization` and value `Bearer <AUTOMATION_TOKEN>`. Select that credential on the HTTP Request node.
4. Execute manually to check the response. Set the desired workflow timezone and publish the workflow when ready. Celery Beat can run alongside the dispatcher because both paths use the same database claims.

See [n8n's import and export instructions](https://docs.n8n.io/workflows/export-import/) for more on sharing exports.

## Development and verification

```text
backend/      FastAPI, SQLAlchemy, Alembic, Celery, tests and Compose smoke test
frontend/     React, TypeScript, Tailwind CSS and the production Nginx image
n8n/          Importable workflow JSON
docs/         Demo screenshots
.github/      CI and dependency updates
```

For backend tests, use Python 3.12 and a dedicated empty PostgreSQL database whose name ends in `_test`. Set `DATABASE_URL` and keep `DEMO_MODE=true`.

```sh
cd backend
python -m pip install -r requirements-test.txt
python -m pytest -q
alembic check
```

The frontend build uses a committed lockfile. From `frontend/`, run `npm ci` and `npm run build` with Node 22. For local development, `npm run dev` proxies API requests to a FastAPI instance on port 8000. Run `alembic upgrade head`, `python -m app.seed`, and `uvicorn app.main:app` from `backend/` for a local demo API. Compose starts the full worker and broker stack.

GitHub Actions runs the PostgreSQL tests, checks the migration against ORM metadata, builds the web image, and exercises the Compose notification flow. The test suite uses synthetic contacts and intercepts provider HTTP calls.

## Screenshots

| Weekly calendar | Customer booking |
| --- | --- |
| ![Weekly appointment calendar](docs/screenshots/calendar.jpg) | ![Public booking portal](docs/screenshots/booking.jpg) |
| **Notification activity** | **Mobile overview** |
| ![Reminder and calendar job delivery log](docs/screenshots/reminders.jpg) | ![Responsive mobile dashboard](docs/screenshots/mobile.jpg) |

Licensed under the [MIT License](LICENSE).
