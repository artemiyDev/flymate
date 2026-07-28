"""Prepare the existing FlyMate schema for the Telegram Mini App.

Revision ID: 20260728_01
Revises:
Create Date: 2026-07-28
"""

from alembic import op
import sqlalchemy as sa


revision = "20260728_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "notifications_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.execute("UPDATE flight_subscriptions SET max_price = NULL WHERE max_price = 999999999")
    op.alter_column(
        "flight_subscriptions",
        "max_price",
        existing_type=sa.Numeric(12, 2),
        nullable=True,
    )
    op.alter_column("flight_subscriptions", "origin", existing_type=sa.Text(), nullable=False)
    op.alter_column("flight_subscriptions", "destination", existing_type=sa.Text(), nullable=False)
    op.execute(
        """
        DO $$ BEGIN
          ALTER TABLE flight_subscriptions
            ADD CONSTRAINT subs_max_price_check CHECK (max_price IS NULL OR max_price > 0);
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$ BEGIN
          ALTER TABLE flight_subscriptions
            ADD CONSTRAINT subs_date_range_check CHECK (range_to >= range_from);
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE flight_subscriptions DROP CONSTRAINT IF EXISTS subs_date_range_check")
    op.execute("ALTER TABLE flight_subscriptions DROP CONSTRAINT IF EXISTS subs_max_price_check")
    op.execute("UPDATE flight_subscriptions SET max_price = 999999999 WHERE max_price IS NULL")
    op.alter_column(
        "flight_subscriptions",
        "max_price",
        existing_type=sa.Numeric(12, 2),
        nullable=False,
    )
    op.drop_column("users", "notifications_enabled")
