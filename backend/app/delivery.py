import re
from datetime import timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.service_account import Credentials
from sqlalchemy import select

from .booking import ACTIVE, manage_url
from .config import config
from .db import SessionLocal, now_utc
from .models import Booking, Job

BATCH = 40
LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 5


class DeliveryFailure(Exception):
    def __init__(self, detail, retry=False, ambiguous=False, retry_after=0):
        super().__init__(detail)
        self.retry = retry
        self.ambiguous = ambiguous
        self.retry_after = retry_after


def checked(response, idempotent=False):
    status = response.status_code
    if 200 <= status < 300:
        return
    if status == 429:
        retry_after = response.headers.get("Retry-After", "0")
        seconds = min(86400, int(retry_after)) if retry_after.isdecimal() and len(retry_after) <= 6 else 0
        raise DeliveryFailure("Provider rate limit", retry=True, retry_after=seconds)
    if status == 408 or status >= 500:
        raise DeliveryFailure(f"Provider HTTP {status}", retry=idempotent, ambiguous=not idempotent)
    raise DeliveryFailure(f"Provider HTTP {status}")


def calendar_sync(client, booking):
    cfg = config()
    try:
        creds = Credentials.from_service_account_file(
            cfg.google_service_account_file, scopes=["https://www.googleapis.com/auth/calendar.events"],
        )
        request = Request()
        creds.refresh(lambda *args, **kwargs: request(*args, **{**kwargs, "timeout": 10}))
    except GoogleAuthError as exc:
        raise DeliveryFailure("Google authentication failed", retry=True) from exc
    except (OSError, ValueError) as exc:
        raise DeliveryFailure("Invalid Google service account file") from exc
    collection = f"https://www.googleapis.com/calendar/v3/calendars/{quote(cfg.google_calendar_id, safe='')}/events"
    item = f"{collection}/{booking.id}"
    headers = {"Authorization": f"Bearer {creds.token}"}
    if booking.status == "cancelled":
        response = client.delete(item, headers=headers)
        if response.status_code not in {404, 410}:
            checked(response, idempotent=True)
        return
    event = {
        "summary": f"{cfg.business_name} · Appointment",
        "start": {"dateTime": booking.starts_at.isoformat()},
        "end": {"dateTime": booking.ends_at.isoformat()},
        "visibility": "private",
    }
    response = client.put(item, headers=headers, json=event)
    if response.status_code == 404:
        response = client.post(collection, headers=headers, json={"id": booking.id, **event})
        if response.status_code == 409:
            response = client.put(item, headers=headers, json=event)
    checked(response, idempotent=True)


def deliver(job, booking):
    cfg = config()
    if cfg.demo_mode:
        return "Simulated delivery"
    link = manage_url(booking.id)
    local = booking.starts_at.astimezone(ZoneInfo(cfg.business_timezone))
    appointment = local.strftime("%a, %b %d at %H:%M %Z")
    if job.kind == "review":
        text = f"Thank you for visiting {cfg.business_name}. We'd love your feedback: {cfg.review_url}"
        template = cfg.whatsapp_review_template
        parameters = [cfg.business_name, cfg.review_url]
    else:
        text = f"Reminder from {cfg.business_name}: your appointment is {appointment}. Manage it here: {link}"
        template = cfg.whatsapp_reminder_template
        parameters = [cfg.business_name, appointment, link]
    try:
        with httpx.Client(timeout=10) as client:
            if job.channel == "google":
                calendar_sync(client, booking)
            elif job.channel == "telegram":
                token = cfg.telegram_bot_token.get_secret_value()
                response = client.post(f"https://api.telegram.org/bot{token}/sendMessage", json={
                    "chat_id": booking.telegram_chat_id, "text": text, "link_preview_options": {"is_disabled": True},
                })
                checked(response)
            else:
                number_id = quote(cfg.whatsapp_phone_number_id, safe="")
                response = client.post(
                    f"https://graph.facebook.com/{cfg.whatsapp_api_version}/{number_id}/messages",
                    headers={"Authorization": f"Bearer {cfg.whatsapp_access_token.get_secret_value()}"},
                    json={
                        "messaging_product": "whatsapp", "type": "template", "to": booking.phone.lstrip("+"),
                        "template": {
                            "name": template, "language": {"code": cfg.whatsapp_template_language},
                            "components": [{"type": "body", "parameters": [
                                {"type": "text", "text": re.sub(r"\s+", " ", value).strip()} for value in parameters
                            ]}],
                        },
                    },
                )
                checked(response)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise DeliveryFailure("Connection unavailable", retry=True) from exc
    except httpx.TransportError as exc:
        safe = job.channel == "google"
        raise DeliveryFailure("Provider outcome uncertain", retry=safe, ambiguous=not safe) from exc
    return "Accepted by provider"


def eligibility(job, booking, when):
    if booking.revision != job.revision:
        return "Booking changed"
    if job.kind == "calendar":
        return None
    if job.kind == "review":
        if booking.status != "completed" or when >= booking.ends_at + timedelta(days=7):
            return "Review window closed"
    elif booking.status not in ACTIVE or when >= booking.starts_at:
        return "Appointment window closed"
    elif job.kind == "reminder_24h" and when >= booking.starts_at - timedelta(hours=1):
        return "Superseded by one-hour reminder"
    if job.channel == "telegram" and not booking.telegram_chat_id:
        return "Waiting for Telegram connection"
    return None


def process_one(job_id, when, provider):
    # Persist the claim before contacting a non-idempotent provider.
    with SessionLocal.begin() as db:
        job = db.scalar(select(Job).where(Job.id == job_id).with_for_update(skip_locked=True))
        if job is None or job.status != "queued" or job.due_at > when:
            return False
        job.status, job.claimed_at = "sending", when

    with SessionLocal.begin() as db:
        booking_id = db.scalar(select(Job.booking_id).where(Job.id == job_id))
        booking = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update())
        job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if booking is None or job is None or job.status != "sending":
            return False
        reason = eligibility(job, booking, when)
        if reason == "Waiting for Telegram connection":
            job.status, job.due_at, job.detail = "queued", when + timedelta(minutes=5), reason
            return True
        if reason:
            job.status, job.detail = "skipped", reason
            return True
        job.attempts += 1
        try:
            job.detail = provider(job, booking)
        except DeliveryFailure as failure:
            job.detail = str(failure)
            if failure.retry and job.attempts < MAX_ATTEMPTS:
                delay = max(failure.retry_after, 30 * 2 ** (job.attempts - 1))
                job.status, job.due_at = "queued", when + timedelta(seconds=delay)
            else:
                job.status = "unknown" if failure.ambiguous else "failed"
        else:
            job.status, job.sent_at = "sent", when
    return True


def dispatch(when=None, provider=deliver, booking_id=None):
    scan_time = when or now_utc()
    filter_booking = [Job.booking_id == booking_id] if booking_id else []
    with SessionLocal.begin() as db:
        stranded = db.scalars(select(Job).where(
            Job.status == "sending", Job.claimed_at <= scan_time - LEASE, *filter_booking,
        ).limit(BATCH).with_for_update(skip_locked=True))
        for job in stranded:
            job.attempts += 1
            recover = job.channel == "google" and job.attempts < MAX_ATTEMPTS
            job.status = "queued" if recover else "unknown"
            job.detail = "Interrupted delivery"
        db.flush()
        due = list(db.scalars(select(Job.id).where(
            Job.status == "queued", Job.due_at <= scan_time, *filter_booking,
        ).order_by(Job.due_at, Job.id).limit(BATCH)))
    return sum(process_one(job_id, when or now_utc(), provider) for job_id in due)
