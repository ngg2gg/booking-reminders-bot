"""Create catalogue, bookings, slot reservations, and notification outbox."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "services",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("category", sa.String(50), nullable=False),
        sa.Column("duration", sa.Integer, nullable=False),
        sa.Column("price_cents", sa.Integer, nullable=False),
        sa.Column("resource", sa.String(60), nullable=False),
        sa.Column("color", sa.String(20), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.CheckConstraint("duration > 0 AND duration % 15 = 0", name="service_duration_grid"),
        sa.CheckConstraint("price_cents >= 0", name="service_nonnegative_price"),
    )
    op.create_table(
        "bookings",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("service_id", sa.String(40), sa.ForeignKey("services.id"), nullable=False),
        sa.Column("resource", sa.String(60), nullable=False),
        sa.Column("service_name", sa.String(100), nullable=False),
        sa.Column("customer_name", sa.String(100), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("phone", sa.String(20)),
        sa.Column("telegram_chat_id", sa.String(32)),
        sa.Column("telegram_opt_in", sa.Boolean, nullable=False),
        sa.Column("whatsapp_opt_in", sa.Boolean, nullable=False),
        sa.Column("starts_at", timestamp, nullable=False),
        sa.Column("ends_at", timestamp, nullable=False),
        sa.Column("created_at", timestamp, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("price_cents", sa.Integer, nullable=False),
        sa.CheckConstraint("ends_at > starts_at", name="booking_positive_interval"),
        sa.CheckConstraint("status IN ('pending','confirmed','completed','cancelled')", name="booking_status"),
    )
    op.create_index("ix_bookings_start", "bookings", ["starts_at"])
    op.create_table(
        "reservations",
        sa.Column("resource", sa.String(60), primary_key=True),
        sa.Column("starts_at", timestamp, primary_key=True),
        sa.Column("booking_id", sa.String(32), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False),
    )
    op.create_index("ix_reservations_booking_id", "reservations", ["booking_id"])
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("booking_id", sa.String(32), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("due_at", timestamp, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("claimed_at", timestamp),
        sa.Column("sent_at", timestamp),
        sa.Column("detail", sa.String(120)),
        sa.UniqueConstraint("booking_id", "revision", "kind", "channel", name="uq_job_delivery"),
    )
    op.create_index("ix_jobs_due", "jobs", ["status", "due_at"])


def downgrade():
    for table in ("jobs", "reservations", "bookings", "services"):
        op.drop_table(table)
