import hmac
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field, StringConstraints, model_validator
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .booking import (
    availability, capability, change_booking, create_booking, get_booking, valid_capability,
)
from .config import config
from .db import db_session, now_utc
from .models import Booking, Job, Service

Db = Annotated[Session, Depends(db_session)]
Phone = Annotated[str, StringConstraints(pattern=r"^\+[1-9][0-9]{7,14}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class BookingInput(BaseModel):
    service_id: str = Field(min_length=1, max_length=40)
    starts_at: datetime
    customer_name: Name
    email: EmailStr
    phone: Phone | None = None
    telegram_opt_in: bool = False
    whatsapp_opt_in: bool = False

    @model_validator(mode="after")
    def require_whatsapp_phone(self):
        if self.whatsapp_opt_in and not self.phone:
            raise ValueError("Enter a WhatsApp number in international format.")
        return self


class Action(BaseModel):
    action: Literal["confirm", "cancel", "reschedule", "complete"]
    starts_at: datetime | None = None

    @model_validator(mode="after")
    def require_time(self):
        if self.action == "reschedule" and self.starts_at is None:
            raise ValueError("Choose a new time.")
        return self


class ServiceUpdate(BaseModel):
    active: bool
    price_cents: int = Field(ge=0, le=10000000)


class ServiceInput(ServiceUpdate):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")]
    name: Name
    description: str = Field(min_length=2, max_length=240)
    category: str = Field(min_length=2, max_length=50)
    resource: str = Field(min_length=1, max_length=60)
    duration: Literal[15, 30, 45, 60, 75, 90, 105, 120, 135, 150, 165, 180]
    color: Literal["lavender", "rose", "mint", "peach", "blue"] = "lavender"


class Chat(BaseModel):
    id: int
    type: str


class Message(BaseModel):
    chat: Chat
    text: str = ""


class TelegramUpdate(BaseModel):
    message: Message | None = None


def admin(authorization: Annotated[str, Header()] = ""):
    expected = f"Bearer {config().admin_token.get_secret_value()}"
    if not hmac.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Enter a valid admin access token.", headers={"WWW-Authenticate": "Bearer"})


def automation_or_admin(authorization: Annotated[str, Header()] = ""):
    token = config().automation_token.get_secret_value()
    if token and hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        return
    admin(authorization)


def customer_token(db, token, lock=False):
    if not valid_capability(token, "manage"):
        raise HTTPException(404, "This booking link is invalid.")
    booking = get_booking(db, token[:32], lock)
    if booking.ends_at + timedelta(days=30) < now_utc():
        raise HTTPException(404, "This booking link has expired.")
    return booking


def service_by_id(db, service_id, public=True):
    service = db.get(Service, service_id)
    if service is None or (public and not service.active):
        raise HTTPException(404, "This service is unavailable.")
    return service


def service_view(service):
    return {key: getattr(service, key) for key in (
        "id", "name", "description", "category", "duration", "price_cents", "resource", "color", "active",
    )}


def booking_view(booking, manage=False):
    result = {key: getattr(booking, key) for key in (
        "id", "service_id", "service_name", "resource", "customer_name", "email", "phone",
        "starts_at", "ends_at", "status", "price_cents", "telegram_opt_in", "whatsapp_opt_in",
    )}
    if manage:
        cfg = config()
        result.update(
            token=capability(booking.id, "manage"),
            telegram_connected=bool(booking.telegram_chat_id),
            telegram_link=(
                f"https://t.me/{cfg.telegram_bot_username}?start={capability(booking.id, 'telegram')}"
                if not cfg.demo_mode and cfg.telegram_bot_username and booking.telegram_opt_in
                and not booking.telegram_chat_id else None
            ),
        )
    return result


def local_today():
    return now_utc().astimezone(ZoneInfo(config().business_timezone)).date()


def window(day, days):
    zone = ZoneInfo(config().business_timezone)
    return (
        datetime.combine(day, datetime.min.time(), zone),
        datetime.combine(day + timedelta(days=days), datetime.min.time(), zone),
    )


app = FastAPI(title="Booking Reminders", version="1.0.0", docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")


@app.middleware("http")
async def prevent_sensitive_caching(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/api/health")
def health(db: Db):
    db.execute(text("SELECT 1 FROM services LIMIT 1"))
    return {"status": "ok"}


@app.get("/api/config")
def public_config():
    cfg = config()
    return {
        "business_name": cfg.business_name, "timezone": cfg.business_timezone, "demo": cfg.demo_mode,
        "demo_admin_access": cfg.demo_mode and cfg.admin_token.get_secret_value() == "demo-admin",
        "telegram": cfg.telegram_enabled, "whatsapp": cfg.whatsapp_enabled,
        "google": cfg.demo_mode or bool(cfg.google_calendar_id), "today": local_today(),
    }


@app.get("/api/services")
def services(db: Db):
    return [service_view(row) for row in db.scalars(select(Service).where(Service.active).order_by(Service.name))]


@app.get("/api/slots")
def slots(db: Db, service_id: str, day: date):
    service = service_by_id(db, service_id)
    return {"slots": availability(db, service, day, now_utc())}


@app.post("/api/bookings", status_code=201)
def create(data: BookingInput, db: Db):
    cfg = config()
    if (data.telegram_opt_in and not cfg.telegram_enabled) or (data.whatsapp_opt_in and not cfg.whatsapp_enabled):
        raise HTTPException(422, "This reminder channel is unavailable.")
    return booking_view(create_booking(db, service_by_id(db, data.service_id), data), manage=True)


@app.get("/api/manage")
def retrieve(db: Db, x_booking_token: Annotated[str, Header()] = ""):
    return booking_view(customer_token(db, x_booking_token), manage=True)


@app.post("/api/manage")
def manage(data: Action, db: Db, x_booking_token: Annotated[str, Header()] = ""):
    if data.action == "complete":
        raise HTTPException(403, "This action requires staff access.")
    booking = change_booking(db, customer_token(db, x_booking_token, True), data.action, data.starts_at)
    return booking_view(booking, manage=True)


@app.get("/api/manage/slots")
def manage_slots(db: Db, day: date, x_booking_token: Annotated[str, Header()] = ""):
    booking = customer_token(db, x_booking_token)
    # Existing reservations retain their original duration even if the catalogue changes.
    service = Service(resource=booking.resource, duration=int((booking.ends_at - booking.starts_at).total_seconds() / 60))
    return {"slots": availability(db, service, day, now_utc(), exclude=booking.id)}


@app.post("/api/webhooks/telegram")
def telegram(data: TelegramUpdate, db: Db, x_telegram_bot_api_secret_token: Annotated[str, Header()] = ""):
    cfg = config()
    expected = cfg.telegram_webhook_secret.get_secret_value()
    if cfg.demo_mode or not expected or not hmac.compare_digest(expected.encode(), x_telegram_bot_api_secret_token.encode()):
        raise HTTPException(403)
    message = data.message
    if message and message.chat.type == "private":
        command, _, token = message.text.partition(" ")
        if command == "/start" and valid_capability(token, "telegram"):
            booking = db.scalar(select(Booking).where(Booking.id == token[:32]).with_for_update())
            if (booking and booking.telegram_opt_in and not booking.telegram_chat_id
                    and booking.status in {"pending", "confirmed"} and booking.starts_at > now_utc()):
                booking.telegram_chat_id = str(message.chat.id)
                db.commit()
                return {"method": "sendMessage", "chat_id": message.chat.id, "text": "Appointment reminders are connected."}
    return {"ok": True}


@app.get("/api/admin/bookings", dependencies=[Depends(admin)])
def admin_bookings(
    db: Db,
    day: date | None = None,
    days: Annotated[int, Query(ge=1, le=92)] = 30,
    status: Literal["pending", "confirmed", "completed", "cancelled"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    after, before = window(day or local_today(), days)
    filters = [Booking.starts_at >= after, Booking.starts_at < before]
    if status:
        filters.append(Booking.status == status)
    rows = db.scalars(select(Booking).where(*filters).order_by(Booking.starts_at, Booking.id).limit(limit).offset(offset))
    return {"items": [booking_view(row) for row in rows], "total": db.scalar(select(func.count()).select_from(Booking).where(*filters))}


@app.post("/api/admin/bookings/{booking_id}", dependencies=[Depends(admin)])
def update_booking(booking_id: str, data: Action, db: Db):
    return booking_view(change_booking(db, get_booking(db, booking_id, True), data.action, data.starts_at, admin=True))


@app.get("/api/admin/bookings/{booking_id}/slots", dependencies=[Depends(admin)])
def admin_slots(booking_id: str, day: date, db: Db):
    booking = get_booking(db, booking_id)
    service = Service(resource=booking.resource, duration=int((booking.ends_at - booking.starts_at).total_seconds() / 60))
    return {"slots": availability(db, service, day, now_utc(), exclude=booking.id)}


@app.get("/api/admin/analytics", dependencies=[Depends(automation_or_admin)])
def analytics(db: Db, days: Annotated[int, Query(ge=7, le=90)] = 30):
    today = local_today()
    since = today - timedelta(days=days - 1)
    after, before = window(since, days)
    zone = ZoneInfo(config().business_timezone)
    rows = list(db.scalars(select(Booking).where(Booking.starts_at >= after, Booking.starts_at < before)))
    counts = Counter(row.status for row in rows)
    revenue = Counter()
    activity = Counter()
    for row in rows:
        day = row.starts_at.astimezone(zone).date()
        activity[day] += 1
        if row.status == "completed":
            revenue[day] += row.price_cents
    prior, _ = window(since - timedelta(days=days), days)
    previous_bookings = db.scalar(select(func.count()).select_from(Booking).where(
        Booking.starts_at >= prior, Booking.starts_at < after))
    return {
        "bookings": len(rows), "revenue_cents": sum(revenue.values()),
        "cancellations": counts["cancelled"], "customers": len({row.email for row in rows}),
        "previous_bookings": previous_bookings, "status": counts,
        "series": [
            {"day": day, "revenue_cents": revenue[day], "bookings": activity[day]}
            for day in (since + timedelta(days=offset) for offset in range(days))
        ],
    }


@app.get("/api/admin/jobs", dependencies=[Depends(admin)])
def jobs(db: Db, limit: Annotated[int, Query(ge=1, le=100)] = 35):
    return [{key: getattr(row, key) for key in (
        "id", "booking_id", "kind", "channel", "status", "due_at", "attempts", "sent_at", "detail",
    )} for row in db.scalars(select(Job).order_by(Job.id.desc()).limit(limit))]


@app.post("/api/admin/dispatch", status_code=202, dependencies=[Depends(automation_or_admin)])
def queue_dispatch():
    from kombu.exceptions import OperationalError
    from .tasks import dispatch_jobs

    try:
        dispatch_jobs.apply_async(retry=False)
    except OperationalError as exc:
        raise HTTPException(503, "The notification queue is temporarily unavailable.") from exc
    return {"accepted": True}


@app.get("/api/admin/services", dependencies=[Depends(admin)])
def catalogue(db: Db):
    return [service_view(row) for row in db.scalars(select(Service).order_by(Service.name))]


@app.post("/api/admin/services", status_code=201, dependencies=[Depends(admin)])
def add_service(data: ServiceInput, db: Db):
    from sqlalchemy.exc import IntegrityError

    service = Service(**data.model_dump())
    db.add(service)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A service with this identifier already exists.") from exc
    return service_view(service)


@app.patch("/api/admin/services/{service_id}", dependencies=[Depends(admin)])
def edit_service(service_id: str, data: ServiceUpdate, db: Db):
    service = service_by_id(db, service_id, public=False)
    service.active, service.price_cents = data.active, data.price_cents
    db.commit()
    return service_view(service)
