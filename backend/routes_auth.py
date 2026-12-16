import uuid
import hashlib
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth_schema import ACCOUNT_TYPES, ensure_auth_schema
from backend.auth_security import (
    admin_code_matches,
    auth_secret_is_secure,
    hash_password,
    issue_token,
    read_token,
    verify_password,
)
from backend.database import engine
from backend.company_schema import ensure_company_schema

router = APIRouter(prefix="/api/auth", tags=["auth"])

_schema_ready = False


class SignUpRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=200)
    account_type: str
    company_name: str | None = Field(default=None, max_length=200)
    admin_code: str | None = Field(default=None, max_length=100)
    invitation_token: str | None = Field(default=None, min_length=32, max_length=128)


class SignInRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)


def _prepare() -> None:
    global _schema_ready
    if _schema_ready:
        return
    try:
        ensure_auth_schema()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="The account database is not reachable. Check DATABASE_URL in backend/.env.",
        ) from exc
    _schema_ready = True


def _clean_email(email: str) -> str:
    cleaned = email.strip().lower()
    if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    return cleaned


def _public_user(row) -> dict:
    return {
        "id": str(row["id"]),
        "full_name": row["full_name"],
        "email": row["email"],
        "account_type": row["account_type"],
        "company_name": row["company_name"],
        "is_active": row["is_active"],
    }


def _session(row) -> dict:
    user = _public_user(row)
    return {"token": issue_token(user), "user": user}


@router.post("/signup")
def signup(body: SignUpRequest):
    _prepare()
    account_type = body.account_type.strip().lower()
    if account_type not in ACCOUNT_TYPES:
        raise HTTPException(
            status_code=422,
            detail="Choose an account type: individual, company, or admin.",
        )

    company_name = (body.company_name or "").strip() or None
    if account_type == "company" and not company_name and not body.invitation_token:
        raise HTTPException(status_code=422, detail="Enter the company name.")
    if account_type != "company":
        company_name = None
    if account_type == "admin":
        if not auth_secret_is_secure():
            raise HTTPException(
                status_code=503,
                detail="Admin provisioning is disabled until a strong AUTH_SECRET (at least 32 varied characters) is configured.",
            )
        if not admin_code_matches(body.admin_code or ""):
            raise HTTPException(status_code=403, detail="That admin access code is not valid.")

    email = _clean_email(body.email)
    full_name = body.full_name.strip()
    invitation = None
    if account_type == "company":
        ensure_company_schema()
        if body.invitation_token:
            with engine.connect() as connection:
                invitation = connection.execute(
                    text(
                        """
                        SELECT i.id, i.organization_id, i.role, o.name AS organization_name,
                               i.status, i.expires_at
                        FROM public.organization_invitations i
                        JOIN public.organizations o ON o.id = i.organization_id
                        WHERE i.token_hash = :token_hash AND lower(i.email) = :email
                        """
                    ),
                    {
                        "token_hash": hashlib.sha256(body.invitation_token.encode()).hexdigest(),
                        "email": email,
                    },
                ).mappings().first()
            if invitation is None or invitation["status"] != "pending" or invitation["expires_at"] <= datetime.now(timezone.utc):
                raise HTTPException(status_code=400, detail="This invitation is invalid, expired, or does not match your email.")
            company_name = invitation["organization_name"]

    try:
        with engine.begin() as connection:
            if invitation:
                current = connection.execute(
                    text(
                        """
                        SELECT status, expires_at FROM public.organization_invitations
                        WHERE id = :id FOR UPDATE
                        """
                    ),
                    {"id": invitation["id"]},
                ).mappings().first()
                if current is None or current["status"] != "pending" or current["expires_at"] <= datetime.now(timezone.utc):
                    raise HTTPException(status_code=400, detail="This invitation is no longer available.")
            if account_type == "admin":
                connection.execute(text("SELECT pg_advisory_xact_lock(784521963)"))
                existing_admin = connection.execute(
                    text("SELECT 1 FROM public.users WHERE account_type = 'admin' LIMIT 1")
                ).first()
                if existing_admin:
                    raise HTTPException(
                        status_code=403,
                        detail="Admin registration is closed. Ask an existing administrator to grant access.",
                    )
            existing = connection.execute(
                text("SELECT id FROM public.users WHERE lower(email) = :email"),
                {"email": email},
            ).first()
            if existing:
                raise HTTPException(
                    status_code=409,
                    detail="An account with that email already exists. Sign in instead.",
                )
            row = connection.execute(
                text(
                    """
                    INSERT INTO public.users
                        (id, full_name, email, account_type, company_name, password_hash)
                    VALUES
                        (:id, :full_name, :email, :account_type, :company_name, :password_hash)
                    RETURNING id, full_name, email, account_type, company_name, is_active
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "full_name": full_name,
                    "email": email,
                    "account_type": account_type,
                    "company_name": company_name,
                    "password_hash": hash_password(body.password),
                },
            ).mappings().one()
            if account_type == "company":
                if invitation:
                    connection.execute(
                        text(
                            """
                            INSERT INTO public.organization_members
                                (organization_id, user_id, role, is_active)
                            VALUES (:organization_id, :user_id, :role, TRUE)
                            """
                        ),
                        {
                            "organization_id": str(invitation["organization_id"]),
                            "user_id": str(row["id"]),
                            "role": invitation["role"],
                        },
                    )
                    connection.execute(
                        text(
                            """
                            UPDATE public.organization_invitations
                            SET status = 'accepted', accepted_at = NOW()
                            WHERE id = :id AND status = 'pending'
                            """
                        ),
                        {"id": invitation["id"]},
                    )
                else:
                    organization_id = str(uuid.uuid4())
                    connection.execute(
                        text(
                            """
                            INSERT INTO public.organizations (id, name, created_by)
                            VALUES (:id, :name, :user_id)
                            """
                        ),
                        {
                            "id": organization_id,
                            "name": company_name,
                            "user_id": str(row["id"]),
                        },
                    )
                    connection.execute(
                        text(
                            """
                            INSERT INTO public.organization_members
                                (organization_id, user_id, role, is_active)
                            VALUES (:organization_id, :user_id, 'owner', TRUE)
                            """
                        ),
                        {"organization_id": organization_id, "user_id": str(row["id"])},
                    )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not create the account. Check the database connection.",
        ) from exc

    return _session(row)


@router.post("/signin")
def signin(body: SignInRequest):
    _prepare()
    email = _clean_email(body.email)
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT id, full_name, email, account_type, company_name, password_hash, is_active
                    FROM public.users
                    WHERE lower(email) = :email
                    """
                ),
                {"email": email},
            ).mappings().first()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not reach the account database.",
        ) from exc

    if row is None or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    if not row["is_active"]:
        raise HTTPException(status_code=403, detail="This account is suspended. Contact OASIS support.")
    return _session(row)


@router.get("/me")
def me(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    payload = read_token(authorization.split(" ", 1)[1].strip())
    if payload is None:
        raise HTTPException(status_code=401, detail="Your session has expired. Sign in again.")
    _prepare()
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT id, full_name, email, account_type, company_name, is_active
                    FROM public.users
                    WHERE id = :id
                    """
                ),
                {"id": payload["sub"]},
            ).mappings().first()
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Could not verify the account.") from exc
    if row is None:
        raise HTTPException(status_code=401, detail="This account no longer exists.")
    if not row["is_active"]:
        raise HTTPException(status_code=403, detail="This account is suspended.")
    return {
        "user": _public_user(row)
    }
