import base64
import hmac
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from .config import config
from .db import now_utc
from .models import Booking, Job, Reservation, Service

STEP = timedelta(minutes=15)
ACTIVE = {"pending", "confirmed"}
REMINDERS = {"reminder_24h": timedelta(hours=24), "reminder_1h": timedelta(hours=1)}


def capability(booking_id, purpose):
    secret = config().app_secret.get_secret_value().encode()
    signature = hmac.digest(secret, f"{purpose}:{booking_id}".encode(), "sha256")[:24]
    return booking_id + base64.urlsafe_b64encode(signature).decode()


def valid_capability(token, purpose):
    return len(token) == 64 and token.isascii() and hmac.compare_digest(capability(token[:32], purpose), token)


def manage_url(booking_id):
    return f"{config().public_url.rstrip('/')}/manage#{capability(booking_id, 'manage')}"


def grid(start, duration):
    return [start + timedelta(minutes=i) for i in range(0, duration, 15)]


def open_hours(day):
    zone = ZoneInfo(config().business_timezone)
    return (datetime.combine(day, time(hour), zone).astimezone(UTC) for hour in (9, 18))


def availability(db, service, day, now, exclude=None):
    local_day = now.astimezone(ZoneInfo(config().business_timezone)).date()
    if day.weekday() == 6 or not local_day <= day <= local_day + timedelta(days=90):
        return []
    opening, closing = open_hours(day)
    query = select(Reservation.starts_at).where(
        Reservation.resource == service.resource,
        Reservation.starts_at >= opening,
        Reservation.starts_at < closing,
    )
    if exclude:
        query = query.where(Reservation.booking_id != exclude)
    reserved = set(db.scalars(query))
    duration = timedelta(minutes=service.duration)
    return [
        start for start in grid(opening, int((closing - opening) / timedelta(minutes=1)))
        if start > now and start + duration <= closing and reserved.isdisjoint(grid(start, service.duration))
    ]


def validate_start(start, duration, now):
    if start.tzinfo is None:
        raise HTTPException(422, "Choose a time with a UTC offset.")
    start = start.astimezone(UTC)
    zone = ZoneInfo(config().business_timezone)
    day = start.astimezone(zone).date()
    opening, closing = open_hours(day)
    if (start <= now or day > now.astimezone(zone).date() + timedelta(days=90)
            or day.weekday() == 6 or start < opening or (start - opening) % STEP
            or start + timedelta(minutes=duration) > closing):
        raise HTTPException(422, "Choose an available time within business hours.")
    return start


def add_job(db, booking, kind, channel, due):
    db.add(Job(booking_id=booking.id, revision=booking.revision, kind=kind, channel=channel, due_at=due))


def channels(booking):
    settings = config()
    if settings.telegram_enabled and booking.telegram_opt_in:
        yield "telegram"
    if settings.whatsapp_enabled and booking.whatsapp_opt_in and booking.phone:
        yield "whatsapp"


def queue_reminders(db, booking, now):
    for kind, offset in REMINDERS.items():
        due = booking.starts_at - offset
        if due >= now:
            for channel in channels(booking):
                add_job(db, booking, kind, channel, due)


def queue_calendar(db, booking, now):
    if config().demo_mode or config().google_calendar_id:
        add_job(db, booking, "calendar", "google", now)


def reserve(db, booking, duration):
    for start in grid(booking.starts_at, duration):
        db.add(Reservation(booking_id=booking.id, resource=booking.resource, starts_at=start))


def commit_booking(db):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "reservations" in str(exc.orig).lower():
            raise HTTPException(409, "That time was just taken. Please choose another.") from exc
        raise


def create_booking(db, service, data, now=None):
    now = now or now_utc()
    start = validate_start(data.starts_at, service.duration, now)
    booking = Booking(
        id=uuid4().hex, service_id=service.id, service_name=service.name, resource=service.resource,
        customer_name=data.customer_name, email=data.email.lower(), phone=data.phone,
        telegram_opt_in=data.telegram_opt_in, whatsapp_opt_in=data.whatsapp_opt_in,
        telegram_chat_id="demo-chat" if config().demo_mode and data.telegram_opt_in else None,
        starts_at=start, ends_at=start + timedelta(minutes=service.duration), price_cents=service.price_cents,
    )
    db.add(booking)
    db.flush()
    reserve(db, booking, service.duration)
    queue_reminders(db, booking, now)
    queue_calendar(db, booking, now)
    commit_booking(db)
    return booking


def get_booking(db, booking_id, lock=False):
    query = select(Booking).where(Booking.id == booking_id)
    booking = db.scalar(query.with_for_update() if lock else query)
    if booking is None:
        raise HTTPException(404, "Booking could not be found.")
    return booking


def change_booking(db, booking, action, start=None, admin=False, now=None):
    now = now or now_utc()
    if action == "confirm" and booking.status == "confirmed":
        return booking
    if (action, booking.status) in {("cancel", "cancelled"), ("complete", "completed")}:
        return booking
    if booking.status not in ACTIVE:
        raise HTTPException(409, "This booking is closed.")
    if action == "complete":
        if not admin or booking.ends_at > now:
            raise HTTPException(409, "Only finished appointments can be marked complete.")
    elif booking.starts_at <= now and (action != "cancel" or not admin):
        raise HTTPException(409, "This appointment has already started.")
    if action == "confirm":
        booking.status = "confirmed"
    else:
        duration = int((booking.ends_at - booking.starts_at) / timedelta(minutes=1))
        if action == "reschedule":
            start = validate_start(start, duration, now)
            if start == booking.starts_at:
                return booking
        booking.revision += 1
        db.execute(update(Job).where(
            Job.booking_id == booking.id, Job.status == "queued"
        ).values(status="skipped", detail="Booking changed"))
        db.execute(delete(Reservation).where(Reservation.booking_id == booking.id))
        if action == "cancel":
            booking.status = "cancelled"
        if action == "complete":
            booking.status = "completed"
            if config().demo_mode or config().review_url:
                for channel in channels(booking):
                    add_job(db, booking, "review", channel, now + timedelta(minutes=30))
        if action == "reschedule":
            booking.starts_at = start
            booking.ends_at = start + timedelta(minutes=duration)
            booking.status = "pending"
            reserve(db, booking, duration)
            queue_reminders(db, booking, now)
        queue_calendar(db, booking, now)
    commit_booking(db)
    return booking
