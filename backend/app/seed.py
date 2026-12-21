from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .booking import add_job, open_hours, queue_calendar, queue_reminders, reserve
from .config import config
from .db import SessionLocal, now_utc
from .models import Booking, Service

CATALOGUE = [
    ("signature-cut", "Signature haircut", "Hair", 60, 8500, "Maya · Chair 01", "lavender", "A personalized cut, wash and finish with a stylist consultation."),
    ("balayage", "Balayage & gloss", "Color", 120, 22000, "Maya · Chair 01", "rose", "Hand-painted highlights finished with a custom gloss and blowout."),
    ("facial", "Renewal facial", "Skincare", 60, 10500, "Sofia · Treatment room", "mint", "A tailored facial with cleansing, gentle exfoliation and hydration."),
    ("brow", "Brow shaping", "Brows", 30, 4200, "Sofia · Treatment room", "peach", "A brow consultation, precision shaping and finishing treatment."),
    ("blowout", "Blowout & styling", "Styling", 45, 5800, "Eli · Chair 02", "blue", "A wash and professional blowout styled to suit the occasion."),
]
CLIENTS = [
    "Isabella Chen", "Amelia Brooks", "Nora Patel", "Olivia Parker", "Charlotte Reed", "Mia Sullivan",
    "Avery Mitchell", "Harper Kim", "Ella Santos", "Sofia Bennett", "Lily Nguyen", "Grace Rivera",
    "Zoe Williams", "Camila Ortiz", "Violet Foster", "Clara Shah", "Jade Morris", "Ruby Lopez",
    "Naomi Hughes", "Ari Flores", "Chloe Walsh", "Eva Martin", "Luna Garcia", "Piper Hayes",
]


def seed():
    cfg = config()
    if not cfg.demo_mode:
        return
    now = now_utc()
    today = now.astimezone(ZoneInfo(cfg.business_timezone)).date()
    with SessionLocal.begin() as db:
        if db.scalar(select(Service.id).limit(1)):
            return
        for sid, name, category, duration, price, resource, color, desc in CATALOGUE:
            db.add(Service(id=sid, name=name, category=category, duration=duration, price_cents=price,
                           resource=resource, color=color, description=desc))
        db.flush()
        for shift in range(-95, 15):
            day = today + timedelta(days=shift)
            if day.weekday() == 6:
                continue
            opening, _ = open_hours(day)
            count = (2, 5, 3, 6, 4, 7, 3)[(shift * 5) % 7] if shift < 0 else 3 + (-shift % 3)
            for i in range(count):
                start = opening + timedelta(minutes=i * 60 + 30)
                sid, name, _, duration, price, resource, _, _ = CATALOGUE[(shift + i) % len(CATALOGUE)]
                end = start + timedelta(minutes=duration)
                past = end <= now
                status = "cancelled" if (shift + 3 * i) % 14 == 0 else (
                    "completed" if past else "pending" if (shift + i) % 4 == 0 else "confirmed"
                )
                client = CLIENTS[(shift * 7 + i * 3) % len(CLIENTS)]
                entry = Booking(
                    id=uuid5(NAMESPACE_URL, f"bloom-demo/{day}/{i}").hex, service_id=sid, service_name=name,
                    resource=resource, customer_name=client, email=f"{client.replace(' ', '.').lower()}@example.com",
                    phone=f"+1202555{100 + (i * 11 + shift) % 100:04d}", telegram_chat_id="demo-chat",
                    telegram_opt_in=i % 2 == 0, whatsapp_opt_in=i % 2 == 1, starts_at=start,
                    ends_at=end, created_at=min(start - timedelta(days=4), now), status=status, price_cents=price,
                )
                db.add(entry)
                db.flush()
                if not past and status != "cancelled":
                    reserve(db, entry, duration)
                    queue_reminders(db, entry, now)
                    queue_calendar(db, entry, now)
                if past and status == "completed" and -2 <= shift:
                    add_job(db, entry, "review", "telegram" if i % 2 == 0 else "whatsapp", now)


if __name__ == "__main__":
    seed()
