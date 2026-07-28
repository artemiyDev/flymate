"""Store user language without CHAR padding.

Revision ID: 20260728_02
Revises: 20260728_01
Create Date: 2026-07-28
"""

from alembic import op


revision = "20260728_02"
down_revision = "20260728_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ALTER COLUMN language DROP DEFAULT")
    op.execute(
        "ALTER TABLE users ALTER COLUMN language TYPE VARCHAR(5) USING btrim(language)"
    )
    op.execute("ALTER TABLE users ALTER COLUMN language SET DEFAULT 'ru'")
    op.execute(
        "ALTER TABLE users ADD CONSTRAINT users_language_check "
        "CHECK (language IN ('ru', 'en'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_language_check")
    op.execute("ALTER TABLE users ALTER COLUMN language DROP DEFAULT")
    op.execute(
        "ALTER TABLE users ALTER COLUMN language TYPE CHAR(5) USING language::CHAR(5)"
    )
    op.execute("ALTER TABLE users ALTER COLUMN language SET DEFAULT 'ru'")
