from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from threading import Barrier

import httpx
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import booking, delivery, main
from app.config import Config, config
from app.db import SessionLocal, engine
from app.models import Booking, Job, Reservation, Service

NOW = datetime(2026, 3, 6, 12, tzinfo=UTC)
START = datetime(2026, 3, 9, 13, tzinfo=UTC)  # 9 AM New York after the DST change.
ADMIN = {"Authorization": "Bearer demo-admin"}


@pytest.fixture(scope="session", autouse=True)
def migrate():
    database = engine.url.database or ""
    assert database.endswith(("_test", "_test.db")), "Use a dedicated test database"
    command.upgrade(AlembicConfig("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def arrange(monkeypatch):
    monkeypatch.setattr(booking, "now_utc", lambda: NOW)
    monkeypatch.setattr(main, "now_utc", lambda: NOW)
    with SessionLocal.begin() as db:
        for model in (Reservation, Job, Booking, Service):
            db.execute(delete(model))
        db.add_all([
            Service(id=sid, name=sid.title(), description="A sample service", category="Test",
                    duration=duration, price_cents=8500, resource="Room 1", color="lavender")
            for sid, duration in [("facial", 60), ("consultation", 30)]
        ])


@pytest.fixture
def client():
    with TestClient(main.app) as client:
        yield client


def payload(start=START, service_id="facial", name="Casey Lane"):
    return {
        "service_id": service_id, "starts_at": start.isoformat(), "customer_name": name,
        "email": "casey@example.com", "phone": "+12025550123", "telegram_opt_in": True, "whatsapp_opt_in": True,
    }


def book(client, **kwargs):
    response = client.post("/api/bookings", json=payload(**kwargs))
    assert response.status_code == 201, response.text
    return response.json()


def test_booking_lifecycle_and_delivery(client, monkeypatch):
    assert client.get("/api/admin/analytics").status_code == 401
    appointment = book(client)
    token = {"X-Booking-Token": appointment["token"]}
    assert client.get("/api/manage", headers=token).json()["id"] == appointment["id"]
    assert client.get("/api/manage", headers={"X-Booking-Token": "x" * 64}).status_code == 404
    assert client.post("/api/manage", headers=token, json={"action": "complete"}).status_code == 403
    assert client.post("/api/manage", headers=token, json={"action": "confirm"}).json()["status"] == "confirmed"
    assert client.post("/api/bookings", json=payload(START + timedelta(minutes=15), "consultation")).status_code == 409
    calls = []

    def provider(job, row):
        calls.append((job.revision, job.kind, job.channel))
        return "Simulated delivery"

    next_start = START + timedelta(days=1)
    response = client.post("/api/manage", headers=token, json={"action": "reschedule", "starts_at": next_start.isoformat()})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "pending"
    assert datetime.fromisoformat(response.json()["starts_at"]) == next_start
    assert client.post("/api/manage", headers=token, json={"action": "confirm"}).status_code == 200
    assert delivery.dispatch(next_start - timedelta(hours=24), provider, appointment["id"]) == 3
    assert delivery.dispatch(next_start - timedelta(hours=24), provider, appointment["id"]) == 0
    assert delivery.dispatch(next_start - timedelta(hours=1), provider, appointment["id"]) == 2
    assert calls == [
        (2, "calendar", "google"), (2, "reminder_24h", "telegram"), (2, "reminder_24h", "whatsapp"),
        (2, "reminder_1h", "telegram"), (2, "reminder_1h", "whatsapp"),
    ]

    finished = next_start + timedelta(hours=1)
    monkeypatch.setattr(booking, "now_utc", lambda: finished)
    monkeypatch.setattr(main, "now_utc", lambda: finished)
    endpoint = f"/api/admin/bookings/{appointment['id']}"
    for _ in range(2):
        assert client.post(endpoint, headers=ADMIN, json={"action": "complete"}).json()["status"] == "completed"
    assert delivery.dispatch(finished + timedelta(minutes=30), provider, appointment["id"]) == 3
    assert calls[-2:] == [(3, "review", "telegram"), (3, "review", "whatsapp")]
    assert client.get("/api/admin/analytics?days=7", headers=ADMIN).json()["revenue_cents"] == 8500


def test_cancel_releases_slot_and_invalidates_pending_reminders(client):
    first = book(client)
    headers = {"X-Booking-Token": first["token"]}
    assert client.post("/api/manage", headers=headers, json={"action": "cancel"}).json()["status"] == "cancelled"
    second = book(client, service_id="consultation")
    assert second["id"] != first["id"]
    calls = []
    delivery.dispatch(START - timedelta(minutes=59), lambda job, row: calls.append(job.kind), first["id"])
    assert calls == ["calendar"]


def test_reschedule_conflict_keeps_original_reservation_and_jobs(client):
    first = book(client)
    second_start = START + timedelta(hours=1)
    book(client, start=second_start)
    headers = {"X-Booking-Token": first["token"]}
    assert client.post("/api/manage", headers=headers, json={
        "action": "reschedule", "starts_at": second_start.isoformat(),
    }).status_code == 409
    assert datetime.fromisoformat(client.get("/api/manage", headers=headers).json()["starts_at"]) == START
    assert client.post("/api/bookings", json=payload()).status_code == 409
    with SessionLocal() as db:
        assert len(list(db.scalars(select(Job).where(Job.booking_id == first["id"], Job.status == "queued")))) == 5


def test_timezone_and_validation(client):
    for day, expected_hour in [(date(2026, 3, 7), 14), (date(2026, 3, 9), 13)]:
        slots = client.get("/api/slots", params={"service_id": "facial", "day": day}).json()["slots"]
        assert datetime.fromisoformat(slots[0]).hour == expected_hour
    assert client.get("/api/slots?service_id=facial&day=2026-03-08").json() == {"slots": []}
    assert client.post("/api/bookings", json=payload(START.replace(tzinfo=None))).status_code == 422
    assert client.post("/api/bookings", json=payload(START + timedelta(minutes=10))).status_code == 422
    assert client.post("/api/bookings", json={**payload(), "phone": None}).status_code == 422


def test_retry_and_uncertain_delivery_policy(client):
    created = book(client)
    when = START - timedelta(hours=24)

    def provider(job, row):
        if job.channel == "telegram" and job.attempts == 1:
            raise delivery.DeliveryFailure("Rate limited", retry=True, retry_after=60)
        if job.channel == "whatsapp":
            raise delivery.DeliveryFailure("Transport outcome unknown", ambiguous=True)
        return "Accepted"

    delivery.dispatch(when, provider, created["id"])
    assert delivery.dispatch(when + timedelta(seconds=59), provider, created["id"]) == 0
    assert delivery.dispatch(when + timedelta(seconds=60), provider, created["id"]) == 1
    jobs = client.get("/api/admin/jobs", headers=ADMIN).json()
    reminders = {job["channel"]: job for job in jobs if job["kind"] == "reminder_24h"}
    assert (reminders["telegram"]["status"], reminders["telegram"]["attempts"]) == ("sent", 2)
    assert (reminders["whatsapp"]["status"], reminders["whatsapp"]["attempts"]) == ("unknown", 1)


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Exercises PostgreSQL concurrency")
def test_concurrent_booking_and_worker_claim(client):
    barrier = Barrier(2)

    def attempt(_):
        barrier.wait(timeout=5)
        return client.post("/api/bookings", json=payload())

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert sorted(response.status_code for response in results) == [201, 409]
    created = next(response.json() for response in results if response.status_code == 201)
    calls = []
    barrier = Barrier(2)

    def run(_):
        barrier.wait(timeout=5)
        return delivery.dispatch(NOW, lambda job, row: calls.append(job.id) or "Accepted", created["id"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        claimed = list(pool.map(run, range(2)))
    assert sum(claimed) == len(calls) == 1


def test_provider_payloads_and_telegram_link(client, monkeypatch):
    created = book(client)
    # Provider HTTP is intercepted. These are synthetic test identifiers.
    cfg = Config(
        demo_mode=False, database_url="postgresql+psycopg://test:test-password@db/booking_test",
        public_url="https://example.com", app_secret="a" * 40, admin_token="b" * 40,
        telegram_bot_token="test-bot", telegram_bot_username="sample_bot", telegram_webhook_secret="c" * 40,
        whatsapp_access_token="test-meta-token", whatsapp_phone_number_id="12345",
    )
    monkeypatch.setattr(main, "config", lambda: cfg)
    monkeypatch.setattr(delivery, "config", lambda: cfg)
    monkeypatch.setattr(booking, "config", lambda: cfg)
    with SessionLocal.begin() as db:
        db.get(Booking, created["id"]).telegram_chat_id = None
    start = {"message": {"chat": {"id": 123, "type": "private"}, "text": f"/start {booking.capability(created['id'], 'telegram')}"}}
    assert client.post("/api/webhooks/telegram", json=start).status_code == 403
    response = client.post("/api/webhooks/telegram", json=start, headers={"X-Telegram-Bot-Api-Secret-Token": "c" * 40})
    assert response.json()["chat_id"] == 123
    observed = []

    def transport(request):
        import json
        observed.append((request.url.host, json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    httpx_client = httpx.Client
    monkeypatch.setattr(delivery.httpx, "Client", lambda **kw: httpx_client(transport=httpx.MockTransport(transport), **kw))
    with SessionLocal() as db:
        row = db.get(Booking, created["id"])
        jobs = db.scalars(select(Job).where(Job.booking_id == row.id, Job.kind == "reminder_24h"))
        for job in jobs:
            assert delivery.deliver(job, row) == "Accepted by provider"
    assert observed[0][0] == "api.telegram.org"
    assert observed[0][1]["chat_id"] == "123"
    assert observed[1][0] == "graph.facebook.com"
    assert observed[1][1]["type"] == "template"
    assert observed[1][1]["to"] == "12025550123"


def test_scoped_automation_auth(client, monkeypatch):
    cfg = config().model_copy(update={"automation_token": Config(automation_token="d" * 32).automation_token})
    monkeypatch.setattr(main, "config", lambda: cfg)
    header = {"Authorization": f"Bearer {'d' * 32}"}
    assert client.get("/api/admin/analytics", headers=header).status_code == 200
    assert client.get("/api/admin/bookings", headers=header).status_code == 401
    assert client.get("/api/admin/jobs", headers=header).status_code == 401


def test_calendar_uses_one_private_event(client, monkeypatch):
    import json

    appointment = book(client)
    cfg = config().model_copy(update={"google_calendar_id": "studio@example.com", "google_service_account_file": "fixture.json"})
    monkeypatch.setattr(delivery, "config", lambda: cfg)

    class ServiceAccount:
        token = "fixture-access-token"

        def refresh(self, request):
            pass

    monkeypatch.setattr(delivery.Credentials, "from_service_account_file", lambda *_args, **_kwargs: ServiceAccount())
    calls = []
    events = {}

    def transport(request):
        assert request.headers["authorization"] == "Bearer fixture-access-token"
        item = request.url.path.rsplit("/", 1)[-1]
        calls.append(request.method)
        if request.method == "POST":
            event = json.loads(request.content)
            events[event["id"]] = event
            return httpx.Response(200)
        if item not in events:
            return httpx.Response(404)
        if request.method == "DELETE":
            del events[item]
            return httpx.Response(204)
        events[item] = json.loads(request.content)
        return httpx.Response(200)

    with SessionLocal() as db, httpx.Client(transport=httpx.MockTransport(transport)) as http:
        row = db.get(Booking, appointment["id"])
        delivery.calendar_sync(http, row)
        assert set(events) == {row.id}
        assert events[row.id]["visibility"] == "private"
        assert row.customer_name not in json.dumps(events[row.id])
        row.starts_at += timedelta(days=1)
        row.ends_at += timedelta(days=1)
        delivery.calendar_sync(http, row)
        assert events[row.id]["start"]["dateTime"] == row.starts_at.isoformat()
        row.status = "cancelled"
        delivery.calendar_sync(http, row)
        delivery.calendar_sync(http, row)
        assert not events
    assert calls == ["PUT", "POST", "PUT", "DELETE", "DELETE"]
