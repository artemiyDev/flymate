"""Add durable price history and notification quality controls.

Revision ID: 20260728_03
Revises: 20260728_02
Create Date: 2026-07-28
"""

from alembic import op
import sqlalchemy as sa


revision = "20260728_03"
down_revision = "20260728_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("flight_subscriptions", sa.Column("return_from", sa.Date(), nullable=True))
    op.add_column("flight_subscriptions", sa.Column("return_to", sa.Date(), nullable=True))
    op.add_column("flight_subscriptions", sa.Column("max_transfers", sa.Integer(), nullable=True))
    op.add_column(
        "flight_subscriptions",
        sa.Column("weekend_only", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "flight_subscriptions",
        sa.Column(
            "notification_frequency",
            sa.String(length=16),
            nullable=False,
            server_default="instant",
        ),
    )
    op.add_column(
        "flight_subscriptions",
        sa.Column(
            "min_drop_percent",
            sa.Numeric(5, 2),
            nullable=False,
            server_default="5",
        ),
    )
    op.add_column(
        "flight_subscriptions",
        sa.Column(
            "min_drop_amount",
            sa.Numeric(12, 2),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column("flight_subscriptions", sa.Column("current_price", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "flight_subscriptions",
        sa.Column("current_departure_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "flight_subscriptions",
        sa.Column("current_return_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("flight_subscriptions", sa.Column("current_airline", sa.String(length=3), nullable=True))
    op.add_column("flight_subscriptions", sa.Column("current_transfers", sa.Integer(), nullable=True))
    op.add_column("flight_subscriptions", sa.Column("current_duration_minutes", sa.Integer(), nullable=True))
    op.add_column("flight_subscriptions", sa.Column("current_deeplink", sa.Text(), nullable=True))
    op.add_column(
        "flight_subscriptions",
        sa.Column("last_notified_price", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "flight_subscriptions",
        sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_check_constraint(
        "subs_return_range_check",
        "flight_subscriptions",
        "(return_from IS NULL AND return_to IS NULL) OR "
        "(return_from IS NOT NULL AND return_to IS NOT NULL AND return_to >= return_from)",
    )
    op.create_check_constraint(
        "subs_max_transfers_check",
        "flight_subscriptions",
        "max_transfers IS NULL OR max_transfers BETWEEN 0 AND 2",
    )
    op.create_check_constraint(
        "subs_notification_frequency_check",
        "flight_subscriptions",
        "notification_frequency IN ('instant','daily')",
    )
    op.create_check_constraint(
        "subs_min_drop_percent_check",
        "flight_subscriptions",
        "min_drop_percent >= 0",
    )
    op.create_check_constraint(
        "subs_min_drop_amount_check",
        "flight_subscriptions",
        "min_drop_amount >= 0",
    )

    op.create_table(
        "price_snapshots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("subscription_id", sa.BigInteger(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.CHAR(length=3), nullable=False),
        sa.Column("departure_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("return_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transfers", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("airline", sa.String(length=3), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("deeplink", sa.Text(), nullable=True),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("price > 0", name="price_snapshots_price_check"),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["flight_subscriptions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fingerprint", name="price_snapshots_fingerprint_key"),
    )
    op.create_index(
        "price_snapshots_subscription_observed_idx",
        "price_snapshots",
        ["subscription_id", "observed_at"],
    )

    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("subscription_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("dedupe_key", sa.String(length=128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN ('pending','sending','sent','failed')",
            name="notification_outbox_status_check",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["flight_subscriptions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key", name="notification_outbox_dedupe_key_uq"),
    )
    op.create_index(
        "notification_outbox_due_idx",
        "notification_outbox",
        ["status", "available_at"],
    )


def downgrade() -> None:
    op.drop_index("notification_outbox_due_idx", table_name="notification_outbox")
    op.drop_table("notification_outbox")
    op.drop_index("price_snapshots_subscription_observed_idx", table_name="price_snapshots")
    op.drop_table("price_snapshots")

    op.drop_constraint("subs_min_drop_amount_check", "flight_subscriptions", type_="check")
    op.drop_constraint("subs_min_drop_percent_check", "flight_subscriptions", type_="check")
    op.drop_constraint("subs_notification_frequency_check", "flight_subscriptions", type_="check")
    op.drop_constraint("subs_max_transfers_check", "flight_subscriptions", type_="check")
    op.drop_constraint("subs_return_range_check", "flight_subscriptions", type_="check")

    for column in (
        "last_notified_at",
        "last_notified_price",
        "current_deeplink",
        "current_duration_minutes",
        "current_transfers",
        "current_airline",
        "current_return_at",
        "current_departure_at",
        "current_price",
        "min_drop_amount",
        "min_drop_percent",
        "notification_frequency",
        "weekend_only",
        "max_transfers",
        "return_to",
        "return_from",
    ):
        op.drop_column("flight_subscriptions", column)
