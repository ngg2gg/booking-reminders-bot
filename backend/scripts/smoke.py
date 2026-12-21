"""Exercise the demo deployment through Nginx, FastAPI, PostgreSQL, Redis, and Celery."""
from datetime import date, timedelta
from time import monotonic, sleep

import httpx
from sqlalchemy import select, update

from app.config import config
from app.db import SessionLocal, now_utc
from app.models import Booking, Job


def run():
    cfg = config()
    if not cfg.demo_mode:
        raise SystemExit("Run this smoke test only against a disposable demo deployment.")
    admin = {"Authorization": f"Bearer {cfg.admin_token.get_secret_value()}"}
    with httpx.Client(base_url="http://web:8080", timeout=8) as client:
        assert client.get("/").raise_for_status().headers["content-type"].startswith("text/html")
        today = date.fromisoformat(client.get("/api/config").raise_for_status().json()["today"])
        service = "signature-cut"
        days = []
        for shift in range(3, 18):
            day = today + timedelta(days=shift)
            slots = client.get("/api/slots", params={"service_id": service, "day": day}).raise_for_status().json()["slots"]
            if slots:
                days.append(slots[0])
            if len(days) == 2:
                break
        payload = {
            "service_id": service, "starts_at": days[0], "customer_name": "CI Demo Customer",
            "email": "ci-demo@example.com", "phone": "+12025550120",
            "telegram_opt_in": True, "whatsapp_opt_in": True,
        }
        created = client.post("/api/bookings", json=payload).raise_for_status().json()
        booking_id = created["id"]
        customer = {"X-Booking-Token": created["token"]}
        try:
            assert client.post("/api/bookings", json=payload).status_code == 409
            assert client.post("/api/manage", headers=customer, json={"action": "confirm"}).raise_for_status().json()["status"] == "confirmed"
            moved = client.post("/api/manage", headers=customer, json={
                "action": "reschedule", "starts_at": days[1],
            }).raise_for_status().json()
            assert moved["starts_at"] == days[1]

            def send_due(kinds, count):
                # Advance delivery due dates for the synthetic fixture only. Celery and
                # the database still claim, deliver, and record through the normal path.
                with SessionLocal.begin() as db:
                    db.execute(update(Job).where(
                        Job.booking_id == booking_id, Job.status == "queued", Job.kind.in_(kinds),
                    ).values(due_at=now_utc()))
                for _ in range(2):
                    assert client.post("/api/admin/dispatch", headers=admin).status_code == 202
                deadline = monotonic() + 22
                while monotonic() < deadline:
                    with SessionLocal() as db:
                        sent = list(db.scalars(select(Job).where(
                            Job.booking_id == booking_id, Job.kind.in_(kinds), Job.status == "sent", Job.revision > 1,
                        )))
                        if len(sent) == count:
                            assert all(job.attempts == 1 and job.detail == "Simulated delivery" for job in sent)
                            assert {job.channel for job in sent} == {"telegram", "whatsapp"}
                            return
                    sleep(.5)
                raise AssertionError(f"Expected {count} dispatched {kinds} jobs")

            send_due(["reminder_24h", "reminder_1h"], 4)
            with SessionLocal.begin() as db:
                row = db.get(Booking, booking_id)
                row.starts_at = now_utc() - timedelta(hours=2)
                row.ends_at = now_utc() - timedelta(hours=1)
            completed = client.post(f"/api/admin/bookings/{booking_id}", headers=admin, json={"action": "complete"})
            assert completed.raise_for_status().json()["status"] == "completed"
            send_due(["review"], 2)
            print("Compose smoke passed: reservation conflict, confirmation, reschedule, both reminders on both channels, completion, and review requests.")
        finally:
            with SessionLocal.begin() as db:
                db.delete(db.get(Booking, booking_id))


if __name__ == "__main__":
    run()
