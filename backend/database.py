import os
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# The app is started from the OASIS root, while DATABASE_URL lives in backend/.env.
load_dotenv(Path(__file__).resolve().parent / ".env")
load_dotenv()


def _normalize_database_url(url: str | None) -> str | None:
    """Percent-encode credentials and require SSL.

    Supabase passwords can contain ``@``. Splitting on the last ``@`` keeps
    the host intact, and SQLAlchemy then receives a URL it can parse.
    """
    if not url or "://" not in url or "@" not in url:
        return url
    scheme, rest = url.split("://", 1)
    creds, hostpart = rest.rsplit("@", 1)
    if ":" not in creds:
        return url
    user, password = creds.split(":", 1)
    if "sslmode=" not in hostpart:
        hostpart = f"{hostpart}{'&' if '?' in hostpart else '?'}sslmode=require"
    return f"{scheme}://{quote(user, safe='')}:{quote(password, safe='')}@{hostpart}"


DATABASE_URL = _normalize_database_url(os.getenv("DATABASE_URL"))
if DATABASE_URL and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL[len("postgres://"):]
elif DATABASE_URL and DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL[len("postgresql://"):]

engine = create_engine(DATABASE_URL, pool_pre_ping=True)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
