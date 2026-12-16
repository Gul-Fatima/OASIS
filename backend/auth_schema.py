"""Ensure public.users can store OASIS accounts.

The table the project starts from points ``id`` at Supabase ``auth.users``.
This app signs people up itself, so the foreign key is removed and the
account columns (role, company, password) are added if they are missing.
"""

from sqlalchemy import text

from backend.database import engine

ACCOUNT_TYPES = ("individual", "company", "admin")

_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS public.users (
        id UUID PRIMARY KEY,
        full_name VARCHAR(150),
        email VARCHAR(255) UNIQUE NOT NULL,
        account_type VARCHAR(20) NOT NULL DEFAULT 'individual',
        company_name VARCHAR(200),
        password_hash TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW()
    )
    """,
    "ALTER TABLE public.users DROP CONSTRAINT IF EXISTS users_id_fkey",
    """
    ALTER TABLE public.users
        ADD COLUMN IF NOT EXISTS account_type VARCHAR(20) NOT NULL DEFAULT 'individual'
    """,
    "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS company_name VARCHAR(200)",
    "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS password_hash TEXT",
    """
    ALTER TABLE public.users
        ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE
    """,
)


def ensure_auth_schema() -> None:
    with engine.begin() as connection:
        for statement in _STATEMENTS:
            connection.execute(text(statement))
        connection.execute(text(
            "ALTER TABLE public.users DROP CONSTRAINT IF EXISTS users_account_type_check"
        ))
        connection.execute(text(
            """
            ALTER TABLE public.users
                ADD CONSTRAINT users_account_type_check
                CHECK (account_type IN ('individual', 'company', 'admin'))
            """
        ))
