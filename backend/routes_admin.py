"""Platform administration endpoints.

All data access stays on the server-side PostgreSQL connection. Admin
authorization is checked against the current database user on every request.
"""

from __future__ import annotations

import csv
import json
import os
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from io import StringIO
from typing import Any, Iterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from backend.auth_schema import ensure_auth_schema
from backend.auth_security import auth_secret_is_secure, read_token
from backend.database import engine
from modules.candidate_generation.llm_client import LLMClient

router = APIRouter(prefix="/api/admin", tags=["admin"])

_schema_lock = threading.Lock()
_schema_ready = False

_APPLICATION_TABLES = (
    "users",
    "projects",
    "project_files",
    "analysis_runs",
    "issue_categories",
    "issue_subcategories",
    "findings",
    "optimization_strategies",
    "issue_strategy_mapping",
    "llm_generations",
    "optimization_candidates",
    "optimization_decisions",
    "benchmark_runs",
    "ci_pipeline_runs",
    "ci_finding_comparisons",
)


class UserUpdate(BaseModel):
    account_type: str | None = None
    is_active: bool | None = None
    company_name: str | None = Field(default=None, max_length=200)


class CompanyStatusUpdate(BaseModel):
    is_active: bool


class CategoryWrite(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    is_active: bool | None = None


class SubcategoryWrite(BaseModel):
    category_id: int | None = Field(default=None, gt=0)
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    is_active: bool | None = None


class StrategyWrite(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    original_example: str | None = None
    optimized_example: str | None = None
    expected_benefit: str | None = None
    research_references: str | None = None
    subcategory_ids: list[int] | None = None
    is_active: bool | None = None


def _admin_auth_ready() -> bool:
    return auth_secret_is_secure()


def _ensure_admin_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        try:
            ensure_auth_schema()
            with engine.begin() as connection:
                for statement in (
                    "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE",
                    "ALTER TABLE public.issue_categories ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE",
                    "ALTER TABLE public.issue_subcategories ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE",
                    "ALTER TABLE public.optimization_strategies ADD COLUMN IF NOT EXISTS original_example TEXT",
                    "ALTER TABLE public.optimization_strategies ADD COLUMN IF NOT EXISTS research_references TEXT",
                    "ALTER TABLE public.optimization_strategies ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE",
                    """
                    CREATE TABLE IF NOT EXISTS public.audit_logs (
                        id UUID PRIMARY KEY,
                        admin_id UUID NOT NULL REFERENCES public.users(id),
                        admin_name VARCHAR(150) NOT NULL,
                        admin_email VARCHAR(255) NOT NULL,
                        action VARCHAR(100) NOT NULL,
                        target_type VARCHAR(50) NOT NULL,
                        target_id TEXT,
                        details JSONB NOT NULL DEFAULT '{}'::jsonb,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """,
                    "CREATE INDEX IF NOT EXISTS audit_logs_created_at_idx ON public.audit_logs (created_at DESC)",
                    "CREATE INDEX IF NOT EXISTS audit_logs_admin_id_idx ON public.audit_logs (admin_id)",
                    "ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY",
                ):
                    connection.execute(text(statement))
                for table in _APPLICATION_TABLES:
                    connection.execute(
                        text(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
                    )
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=503,
                detail="Could not prepare the administration schema. Check the PostgreSQL connection and permissions.",
            ) from exc
        _schema_ready = True


@contextmanager
def _connection(write: bool = False) -> Iterator[Connection]:
    try:
        if write:
            with engine.begin() as connection:
                yield connection
        else:
            with engine.connect() as connection:
                yield connection
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="The administration database request failed.") from exc


def _require_admin(authorization: str | None = Header(default=None)) -> dict[str, str]:
    if not _admin_auth_ready():
        raise HTTPException(
            status_code=503,
            detail="Admin access is disabled until a strong AUTH_SECRET (at least 32 characters) is configured.",
        )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in as an administrator.")
    payload = read_token(authorization.split(" ", 1)[1].strip())
    if payload is None:
        raise HTTPException(status_code=401, detail="Your session is invalid or has expired.")

    _ensure_admin_schema()
    with _connection() as connection:
        user = connection.execute(
            text(
                """
                SELECT id, full_name, email, account_type, is_active
                FROM public.users
                WHERE id = :id
                """
            ),
            {"id": payload.get("sub")},
        ).mappings().first()
    if user is None or not user["is_active"]:
        raise HTTPException(status_code=401, detail="This account is unavailable.")
    if user["account_type"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator access is required.")
    return {
        "id": str(user["id"]),
        "full_name": user["full_name"] or "",
        "email": user["email"],
    }


def _audit(
    connection: Connection,
    admin: dict[str, str],
    action: str,
    target_type: str,
    target_id: str | None,
    details: dict[str, Any],
) -> None:
    connection.execute(
        text(
            """
            INSERT INTO public.audit_logs
                (id, admin_id, admin_name, admin_email, action, target_type, target_id, details)
            VALUES
                (:id, :admin_id, :admin_name, :admin_email, :action, :target_type, :target_id,
                 CAST(:details AS JSONB))
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "admin_id": admin["id"],
            "admin_name": admin["full_name"],
            "admin_email": admin["email"],
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": json.dumps(details, default=str),
        },
    )


def _count(connection: Connection, table: str) -> int:
    return int(connection.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one())


def _month_series(connection: Connection, table: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        text(
            f"""
            SELECT to_char(month_start, 'YYYY-MM') AS month,
                   to_char(month_start, 'Mon') AS label,
                   count(record.created_at)::int AS value
            FROM generate_series(
                date_trunc('month', CURRENT_DATE) - INTERVAL '11 months',
                date_trunc('month', CURRENT_DATE),
                INTERVAL '1 month'
            ) AS month_start
            LEFT JOIN public.{table} AS record
                ON record.created_at >= month_start
               AND record.created_at < month_start + INTERVAL '1 month'
            GROUP BY month_start
            ORDER BY month_start
            """
        )
    ).mappings()
    return [dict(row) for row in rows]


def _energy_carbon_series(connection: Connection) -> list[dict[str, Any]]:
    rows = connection.execute(
        text(
            """
            SELECT to_char(month_start, 'YYYY-MM') AS month,
                   coalesce(sum(br.energy_consumption_kwh), 0)::float AS energy_kwh,
                   coalesce(sum(br.carbon_emissions_kg), 0)::float AS carbon_kg
            FROM generate_series(
                date_trunc('month', CURRENT_DATE) - INTERVAL '11 months',
                date_trunc('month', CURRENT_DATE),
                INTERVAL '1 month'
            ) AS month_start
            LEFT JOIN public.benchmark_runs br
                ON br.created_at >= month_start
               AND br.created_at < month_start + INTERVAL '1 month'
               AND lower(coalesce(br.status, '')) IN ('success', 'successful', 'completed', 'passed')
            GROUP BY month_start
            ORDER BY month_start
            """
        )
    ).mappings()
    return [dict(row) for row in rows]


@router.get("/overview")
def overview(admin: dict[str, str] = Depends(_require_admin)) -> dict[str, Any]:
    del admin
    with _connection() as connection:
        user_counts = connection.execute(
            text(
                """
                SELECT count(*)::int AS total,
                       count(*) FILTER (WHERE account_type = 'individual')::int AS individuals,
                       count(*) FILTER (WHERE account_type = 'company')::int AS company_accounts,
                       count(*) FILTER (WHERE account_type = 'admin')::int AS admins
                FROM public.users
                """
            )
        ).mappings().one()
        companies = connection.execute(
            text(
                """
                SELECT count(DISTINCT lower(trim(company_name)))::int
                FROM public.users
                WHERE nullif(trim(company_name), '') IS NOT NULL
                """
            )
        ).scalar_one()
        accepted = connection.execute(
            text(
                """
                SELECT count(*)::int
                FROM public.optimization_decisions
                WHERE lower(trim(decision)) IN ('accept', 'accepted')
                """
            )
        ).scalar_one()
        severity = connection.execute(
            text(
                """
                SELECT lower(coalesce(severity, 'unknown')) AS name, count(*)::int AS value
                FROM public.findings
                GROUP BY lower(coalesce(severity, 'unknown'))
                ORDER BY name
                """
            )
        ).mappings()
        benchmark_metrics = connection.execute(
            text(
                """
                SELECT coalesce(sum(energy_consumption_kwh), 0)::float AS energy_kwh,
                       coalesce(sum(carbon_emissions_kg), 0)::float AS carbon_kg
                FROM public.benchmark_runs
                WHERE lower(coalesce(status, '')) IN ('success', 'successful', 'completed', 'passed')
                """
            )
        ).mappings().one()
        return {
            "metrics": {
                "users": int(user_counts["total"]),
                "individual_users": int(user_counts["individuals"]),
                "company_accounts": int(user_counts["company_accounts"]),
                "companies": int(companies),
                "projects": _count(connection, "projects"),
                "analyses": _count(connection, "analysis_runs"),
                "detected_issues": _count(connection, "findings"),
                "optimization_candidates": _count(connection, "optimization_candidates"),
                "accepted_optimizations": int(accepted),
                "benchmark_runs": _count(connection, "benchmark_runs"),
                "energy_kwh": float(benchmark_metrics["energy_kwh"]),
                "carbon_kg": float(benchmark_metrics["carbon_kg"]),
            },
            "charts": {
                "user_registrations": _month_series(connection, "users"),
                "project_activity": _month_series(connection, "projects"),
                "analysis_activity": _month_series(connection, "analysis_runs"),
                "user_types": [
                    {"name": "Individual", "value": int(user_counts["individuals"])},
                    {"name": "Company", "value": int(user_counts["company_accounts"])},
                ],
                "issue_severity": [dict(row) for row in severity],
                "energy_carbon": _energy_carbon_series(connection),
            },
        }


@router.get("/users")
def list_users(
    q: str = Query(default="", max_length=200),
    account_type: str | None = Query(default=None, pattern="^(individual|company|admin)$"),
    is_active: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    del admin
    filters = [
        "(:q = '' OR u.full_name ILIKE :pattern OR u.email ILIKE :pattern OR coalesce(u.company_name, '') ILIKE :pattern)"
    ]
    params: dict[str, Any] = {
        "q": q.strip(),
        "pattern": f"%{q.strip()}%",
        "limit": limit,
        "offset": offset,
    }
    if account_type:
        filters.append("u.account_type = :account_type")
        params["account_type"] = account_type
    if is_active is not None:
        filters.append("u.is_active = :is_active")
        params["is_active"] = is_active
    where_clause = " AND ".join(filters)
    with _connection() as connection:
        total = connection.execute(
            text(f"SELECT count(*) FROM public.users u WHERE {where_clause}"), params
        ).scalar_one()
        rows = connection.execute(
            text(
                f"""
                SELECT u.id::text AS id, u.full_name, u.email, u.account_type,
                       u.company_name, u.created_at, u.is_active,
                       (SELECT count(*)::int FROM public.projects p WHERE p.user_id = u.id) AS projects,
                       (SELECT count(*)::int
                        FROM public.analysis_runs ar JOIN public.projects p ON p.id = ar.project_id
                        WHERE p.user_id = u.id) AS analyses
                FROM public.users u
                WHERE {where_clause}
                ORDER BY u.created_at DESC NULLS LAST
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        ).mappings()
        return {"users": [dict(row) for row in rows], "total": int(total), "limit": limit, "offset": offset}


@router.patch("/users/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdate,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    try:
        user_id = str(uuid.UUID(user_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid user id.") from exc
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide an account type or account status to update.")
    if "account_type" in changes and changes["account_type"] not in ("individual", "company", "admin"):
        raise HTTPException(status_code=422, detail="Unsupported account type.")
    if user_id == admin["id"]:
        raise HTTPException(status_code=409, detail="Administrators cannot change their own role or status.")
    with _connection(write=True) as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(784521964)"))
        user = connection.execute(
            text(
                """
                SELECT id::text AS id, full_name, email, account_type, is_active
                FROM public.users WHERE id = :id FOR UPDATE
                """
            ),
            {"id": user_id},
        ).mappings().first()
        if user is None:
            raise HTTPException(status_code=404, detail="User not found.")
        values = {**user, **changes}
        if values["account_type"] == "company" and not (values.get("company_name") or "").strip():
            raise HTTPException(status_code=422, detail="A company account must have a company name.")
        if user["account_type"] == "admin" and user["is_active"] and (
            values["account_type"] != "admin" or not values["is_active"]
        ):
            remaining = connection.execute(
                text(
                    """
                    SELECT count(*) FROM public.users
                    WHERE account_type = 'admin' AND is_active AND id <> :id
                    """
                ),
                {"id": user_id},
            ).scalar_one()
            if remaining < 1:
                raise HTTPException(status_code=409, detail="The last active administrator cannot be disabled or demoted.")
        assignments = ", ".join(f"{key} = :{key}" for key in changes)
        updated = connection.execute(
            text(
                f"""
                UPDATE public.users SET {assignments}
                WHERE id = :id
                RETURNING id::text AS id, full_name, email, account_type, company_name, created_at, is_active
                """
            ),
            {**changes, "id": user_id},
        ).mappings().one()
        _audit(
            connection,
            admin,
            "user.updated",
            "user",
            user_id,
            {
                "before": {
                    "account_type": user["account_type"],
                    "is_active": user["is_active"],
                },
                "after": changes,
            },
        )
        return {"user": dict(updated)}


@router.get("/companies")
def list_companies(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    del admin
    params = {"pattern": f"%{q.strip()}%", "limit": limit, "offset": offset}
    with _connection() as connection:
        rows = connection.execute(
            text(
                """
                WITH company_users AS (
                    SELECT lower(trim(company_name)) AS company_key,
                           min(trim(company_name)) AS company_name,
                           count(*)::int AS member_count,
                           bool_and(is_active)::boolean AS is_active,
                           min(created_at) AS registered_at,
                           count(*) FILTER (WHERE account_type = 'company')::int AS company_accounts
                    FROM public.users
                    WHERE nullif(trim(company_name), '') IS NOT NULL
                    GROUP BY lower(trim(company_name))
                )
                SELECT cu.company_key, cu.company_name, cu.member_count, cu.is_active,
                       cu.registered_at, cu.company_accounts,
                       count(DISTINCT p.id)::int AS project_count,
                       count(DISTINCT ar.id)::int AS analysis_count,
                       max(ar.created_at) AS last_activity
                FROM company_users cu
                LEFT JOIN public.users u ON lower(trim(u.company_name)) = cu.company_key
                LEFT JOIN public.projects p ON p.user_id = u.id
                LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
                WHERE cu.company_name ILIKE :pattern
                GROUP BY cu.company_key, cu.company_name, cu.member_count, cu.is_active,
                         cu.registered_at, cu.company_accounts
                ORDER BY cu.registered_at DESC NULLS LAST
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        ).mappings()
        total = connection.execute(
            text(
                """
                SELECT count(*) FROM (
                    SELECT lower(trim(company_name))
                    FROM public.users
                    WHERE nullif(trim(company_name), '') IS NOT NULL
                      AND trim(company_name) ILIKE :pattern
                    GROUP BY lower(trim(company_name))
                ) companies
                """
            ),
            {"pattern": params["pattern"]},
        ).scalar_one()
        return {"companies": [dict(row) for row in rows], "total": int(total), "limit": limit, "offset": offset}


@router.patch("/companies/{company_key}/status")
def update_company_status(
    company_key: str,
    body: CompanyStatusUpdate,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    company_key = company_key.strip().lower()
    if not company_key:
        raise HTTPException(status_code=422, detail="Company name is required.")
    with _connection(write=True) as connection:
        users = connection.execute(
            text(
                """
                SELECT id::text AS id, is_active
                FROM public.users
                WHERE lower(trim(company_name)) = :company_key
                FOR UPDATE
                """
            ),
            {"company_key": company_key},
        ).mappings().all()
        if not users:
            raise HTTPException(status_code=404, detail="Company not found.")
        if not body.is_active and any(user["id"] == admin["id"] for user in users):
            raise HTTPException(status_code=409, detail="You cannot suspend a company account you belong to.")
        result = connection.execute(
            text(
                """
                UPDATE public.users SET is_active = :is_active
                WHERE lower(trim(company_name)) = :company_key
                """
            ),
            {"company_key": company_key, "is_active": body.is_active},
        )
        affected = int(result.rowcount)
        _audit(
            connection,
            admin,
            "company.status_changed",
            "company",
            company_key,
            {"is_active": body.is_active, "affected_accounts": affected},
        )
        return {"company_key": company_key, "is_active": body.is_active, "affected_accounts": affected}


@router.get("/projects")
def list_projects(
    q: str = Query(default="", max_length=200),
    owner_type: str | None = Query(default=None, pattern="^(individual|company)$"),
    company: str | None = Query(default=None, max_length=200),
    status: str | None = Query(default=None, max_length=30),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    del admin
    filters = ["(:q = '' OR p.name ILIKE :pattern OR u.full_name ILIKE :pattern OR u.company_name ILIKE :pattern)"]
    params: dict[str, Any] = {
        "q": q.strip(),
        "pattern": f"%{q.strip()}%",
        "limit": limit,
        "offset": offset,
    }
    if owner_type:
        filters.append(
            "(CASE WHEN nullif(trim(u.company_name), '') IS NULL THEN 'individual' ELSE 'company' END) = :owner_type"
        )
        params["owner_type"] = owner_type
    if company:
        filters.append("lower(trim(u.company_name)) = lower(trim(:company))")
        params["company"] = company.strip()
    if status:
        filters.append(
            "coalesce((SELECT lower(ar.status) FROM public.analysis_runs ar WHERE ar.project_id = p.id ORDER BY ar.created_at DESC LIMIT 1), 'active') = :status"
        )
        params["status"] = status
    where_clause = " AND ".join(filters)
    with _connection() as connection:
        rows = connection.execute(
            text(
                f"""
                SELECT p.id::text AS id, p.name, p.programming_language,
                       p.created_at, p.updated_at, u.full_name AS owner_name,
                       u.email AS owner_email, u.account_type AS owner_account_type,
                       u.company_name, count(DISTINCT ar.id)::int AS analysis_runs,
                       count(DISTINCT ar.id) FILTER (
                           WHERE lower(coalesce(ar.status, '')) LIKE '%fail%'
                              OR lower(coalesce(ar.status, '')) LIKE '%error%'
                       )::int AS failed_analyses,
                       max(ar.created_at) AS last_activity,
                       coalesce(
                           (SELECT lower(ar.status) FROM public.analysis_runs ar
                            WHERE ar.project_id = p.id ORDER BY ar.created_at DESC LIMIT 1),
                           'active'
                       ) AS status
                FROM public.projects p
                JOIN public.users u ON u.id = p.user_id
                LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
                WHERE {where_clause}
                GROUP BY p.id, u.full_name, u.email, u.account_type, u.company_name
                ORDER BY p.updated_at DESC NULLS LAST
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        ).mappings()
        total = connection.execute(
            text(
                f"""
                SELECT count(*) FROM public.projects p
                JOIN public.users u ON u.id = p.user_id
                WHERE {where_clause}
                """
            ),
            params,
        ).scalar_one()
        return {"projects": [dict(row) for row in rows], "total": int(total), "limit": limit, "offset": offset}


@router.get("/taxonomy")
def get_taxonomy(admin: dict[str, str] = Depends(_require_admin)) -> dict[str, Any]:
    del admin
    with _connection() as connection:
        categories = connection.execute(
            text(
                """
                SELECT c.id, c.name, c.description, c.is_active,
                       count(DISTINCT s.id)::int AS subcategory_count,
                       count(DISTINCT f.id)::int AS finding_count
                FROM public.issue_categories c
                LEFT JOIN public.issue_subcategories s ON s.category_id = c.id
                LEFT JOIN public.findings f ON f.subcategory_id = s.id
                GROUP BY c.id
                ORDER BY c.name
                """
            )
        ).mappings()
        subcategories = connection.execute(
            text(
                """
                SELECT s.id, s.category_id, s.name, s.description, s.is_active,
                       c.name AS category_name, count(DISTINCT f.id)::int AS finding_count,
                       count(DISTINCT m.strategy_id)::int AS strategy_count
                FROM public.issue_subcategories s
                JOIN public.issue_categories c ON c.id = s.category_id
                LEFT JOIN public.findings f ON f.subcategory_id = s.id
                LEFT JOIN public.issue_strategy_mapping m ON m.subcategory_id = s.id
                GROUP BY s.id, c.name
                ORDER BY c.name, s.name
                """
            )
        ).mappings()
        return {
            "categories": [dict(row) for row in categories],
            "subcategories": [dict(row) for row in subcategories],
        }


@router.post("/taxonomy/categories", status_code=201)
def create_category(
    body: CategoryWrite,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Category name is required.")
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                """
                INSERT INTO public.issue_categories (name, description)
                VALUES (:name, :description)
                RETURNING id, name, description, is_active
                """
            ),
            {"name": name, "description": body.description},
        ).mappings().one()
        _audit(connection, admin, "taxonomy.category_created", "issue_category", str(row["id"]), dict(row))
        return {"category": dict(row)}


@router.patch("/taxonomy/categories/{category_id}")
def update_category(
    category_id: int,
    body: CategoryWrite,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide a category field to update.")
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="Category name cannot be blank.")
    with _connection(write=True) as connection:
        old = connection.execute(
            text("SELECT id, name, description, is_active FROM public.issue_categories WHERE id = :id FOR UPDATE"),
            {"id": category_id},
        ).mappings().first()
        if old is None:
            raise HTTPException(status_code=404, detail="Category not found.")
        assignments = ", ".join(f"{key} = :{key}" for key in changes)
        row = connection.execute(
            text(f"UPDATE public.issue_categories SET {assignments} WHERE id = :id RETURNING id, name, description, is_active"),
            {**changes, "id": category_id},
        ).mappings().one()
        _audit(connection, admin, "taxonomy.category_updated", "issue_category", str(category_id), {"before": dict(old), "after": changes})
        return {"category": dict(row)}


@router.delete("/taxonomy/categories/{category_id}")
def delete_category(
    category_id: int,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    with _connection(write=True) as connection:
        category = connection.execute(
            text("SELECT id, name, is_active FROM public.issue_categories WHERE id = :id FOR UPDATE"),
            {"id": category_id},
        ).mappings().first()
        if category is None:
            raise HTTPException(status_code=404, detail="Category not found.")
        referenced = connection.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1 FROM public.issue_subcategories s
                    LEFT JOIN public.findings f ON f.subcategory_id = s.id
                    LEFT JOIN public.optimization_strategies os ON os.subcategory_id = s.id
                    WHERE s.category_id = :id
                      AND (f.id IS NOT NULL OR os.id IS NOT NULL OR EXISTS (
                          SELECT 1 FROM public.issue_strategy_mapping m WHERE m.subcategory_id = s.id
                      ))
                ) OR EXISTS (SELECT 1 FROM public.issue_subcategories WHERE category_id = :id)
                """
            ),
            {"id": category_id},
        ).scalar_one()
        if referenced:
            connection.execute(
                text("UPDATE public.issue_categories SET is_active = FALSE WHERE id = :id"),
                {"id": category_id},
            )
            result = {"deleted": False, "is_active": False, "message": "Category is referenced and was deactivated."}
        else:
            connection.execute(text("DELETE FROM public.issue_categories WHERE id = :id"), {"id": category_id})
            result = {"deleted": True, "message": "Category deleted."}
        _audit(connection, admin, "taxonomy.category_deleted_or_deactivated", "issue_category", str(category_id), result)
        return result


@router.post("/taxonomy/subcategories", status_code=201)
def create_subcategory(
    body: SubcategoryWrite,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    name = (body.name or "").strip()
    if not name or body.category_id is None:
        raise HTTPException(status_code=422, detail="Category and subcategory name are required.")
    with _connection(write=True) as connection:
        parent = connection.execute(
            text("SELECT id FROM public.issue_categories WHERE id = :id AND is_active"),
            {"id": body.category_id},
        ).first()
        if parent is None:
            raise HTTPException(status_code=422, detail="Choose an active category.")
        row = connection.execute(
            text(
                """
                INSERT INTO public.issue_subcategories (category_id, name, description)
                VALUES (:category_id, :name, :description)
                RETURNING id, category_id, name, description, is_active
                """
            ),
            {"category_id": body.category_id, "name": name, "description": body.description},
        ).mappings().one()
        _audit(connection, admin, "taxonomy.subcategory_created", "issue_subcategory", str(row["id"]), dict(row))
        return {"subcategory": dict(row)}


@router.patch("/taxonomy/subcategories/{subcategory_id}")
def update_subcategory(
    subcategory_id: int,
    body: SubcategoryWrite,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide a subcategory field to update.")
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="Subcategory name cannot be blank.")
    with _connection(write=True) as connection:
        old = connection.execute(
            text(
                "SELECT id, category_id, name, description, is_active FROM public.issue_subcategories WHERE id = :id FOR UPDATE"
            ),
            {"id": subcategory_id},
        ).mappings().first()
        if old is None:
            raise HTTPException(status_code=404, detail="Subcategory not found.")
        if "category_id" in changes:
            parent = connection.execute(
                text("SELECT id FROM public.issue_categories WHERE id = :id AND is_active"),
                {"id": changes["category_id"]},
            ).first()
            if parent is None:
                raise HTTPException(status_code=422, detail="Choose an active category.")
        assignments = ", ".join(f"{key} = :{key}" for key in changes)
        row = connection.execute(
            text(
                f"UPDATE public.issue_subcategories SET {assignments} WHERE id = :id RETURNING id, category_id, name, description, is_active"
            ),
            {**changes, "id": subcategory_id},
        ).mappings().one()
        _audit(connection, admin, "taxonomy.subcategory_updated", "issue_subcategory", str(subcategory_id), {"before": dict(old), "after": changes})
        return {"subcategory": dict(row)}


@router.delete("/taxonomy/subcategories/{subcategory_id}")
def delete_subcategory(
    subcategory_id: int,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    with _connection(write=True) as connection:
        row = connection.execute(
            text("SELECT id, name FROM public.issue_subcategories WHERE id = :id FOR UPDATE"),
            {"id": subcategory_id},
        ).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Subcategory not found.")
        referenced = connection.execute(
            text(
                """
                SELECT EXISTS (SELECT 1 FROM public.findings WHERE subcategory_id = :id)
                    OR EXISTS (SELECT 1 FROM public.optimization_strategies WHERE subcategory_id = :id)
                    OR EXISTS (SELECT 1 FROM public.issue_strategy_mapping WHERE subcategory_id = :id)
                """
            ),
            {"id": subcategory_id},
        ).scalar_one()
        if referenced:
            connection.execute(
                text("UPDATE public.issue_subcategories SET is_active = FALSE WHERE id = :id"),
                {"id": subcategory_id},
            )
            result = {"deleted": False, "is_active": False, "message": "Subcategory is referenced and was deactivated."}
        else:
            connection.execute(text("DELETE FROM public.issue_subcategories WHERE id = :id"), {"id": subcategory_id})
            result = {"deleted": True, "message": "Subcategory deleted."}
        _audit(connection, admin, "taxonomy.subcategory_deleted_or_deactivated", "issue_subcategory", str(subcategory_id), result)
        return result


@router.get("/strategies")
def list_strategies(
    q: str = Query(default="", max_length=200),
    is_active: bool | None = None,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    del admin
    filters = ["(:q = '' OR os.name ILIKE :pattern OR os.description ILIKE :pattern)"]
    params: dict[str, Any] = {"q": q.strip(), "pattern": f"%{q.strip()}%"}
    if is_active is not None:
        filters.append("os.is_active = :is_active")
        params["is_active"] = is_active
    with _connection() as connection:
        rows = connection.execute(
            text(
                f"""
                SELECT os.id::text AS id, os.name, os.description, os.original_example,
                       os.optimized_example, os.expected_benefit, os.research_references,
                       os.created_at, os.is_active, primary_sub.id AS primary_subcategory_id,
                       primary_sub.name AS primary_subcategory_name,
                       primary_cat.id AS primary_category_id,
                       primary_cat.name AS primary_category_name,
                       coalesce((
                           SELECT json_agg(json_build_object(
                               'subcategory_id', s.id, 'subcategory_name', s.name,
                               'category_id', c.id, 'category_name', c.name,
                               'relevance_score', m.relevance_score
                           ) ORDER BY c.name, s.name)
                           FROM public.issue_strategy_mapping m
                           JOIN public.issue_subcategories s ON s.id = m.subcategory_id
                           JOIN public.issue_categories c ON c.id = s.category_id
                           WHERE m.strategy_id = os.id
                       ), '[]'::json) AS mappings
                FROM public.optimization_strategies os
                JOIN public.issue_subcategories primary_sub ON primary_sub.id = os.subcategory_id
                JOIN public.issue_categories primary_cat ON primary_cat.id = primary_sub.category_id
                WHERE {" AND ".join(filters)}
                ORDER BY os.created_at DESC NULLS LAST, os.name
                """
            ),
            params,
        ).mappings()
        return {"strategies": [dict(row) for row in rows]}


def _validate_subcategories(connection: Connection, subcategory_ids: list[int]) -> list[int]:
    selected = list(dict.fromkeys(subcategory_ids))
    if not selected:
        raise HTTPException(status_code=422, detail="Assign the strategy to at least one subcategory.")
    rows = connection.execute(
        text(
            """
            SELECT s.id FROM public.issue_subcategories s
            JOIN public.issue_categories c ON c.id = s.category_id
            WHERE s.id = ANY(:ids) AND s.is_active AND c.is_active
            """
        ),
        {"ids": selected},
    ).scalars().all()
    if set(rows) != set(selected):
        raise HTTPException(status_code=422, detail="One or more selected subcategories are missing or inactive.")
    return selected


@router.post("/strategies", status_code=201)
def create_strategy(
    body: StrategyWrite,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Strategy name is required.")
    with _connection(write=True) as connection:
        subcategory_ids = _validate_subcategories(connection, body.subcategory_ids or [])
        strategy_id = str(uuid.uuid4())
        connection.execute(
            text(
                """
                INSERT INTO public.optimization_strategies
                    (id, subcategory_id, name, description, original_example,
                     optimized_example, expected_benefit, research_references)
                VALUES
                    (:id, :subcategory_id, :name, :description, :original_example,
                     :optimized_example, :expected_benefit, :research_references)
                """
            ),
            {
                "id": strategy_id,
                "subcategory_id": subcategory_ids[0],
                "name": name,
                "description": body.description,
                "original_example": body.original_example,
                "optimized_example": body.optimized_example,
                "expected_benefit": body.expected_benefit,
                "research_references": body.research_references,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO public.issue_strategy_mapping
                    (id, subcategory_id, strategy_id, relevance_score)
                VALUES (:id, :subcategory_id, :strategy_id, 1.0)
                """
            ),
            [
                {"id": str(uuid.uuid4()), "subcategory_id": item, "strategy_id": strategy_id}
                for item in subcategory_ids
            ],
        )
        _audit(
            connection,
            admin,
            "knowledge_base.strategy_created",
            "optimization_strategy",
            strategy_id,
            {"name": name, "subcategory_ids": subcategory_ids},
        )
        return {"id": strategy_id, "name": name, "subcategory_ids": subcategory_ids}


@router.patch("/strategies/{strategy_id}")
def update_strategy(
    strategy_id: str,
    body: StrategyWrite,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    try:
        strategy_id = str(uuid.UUID(strategy_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid strategy id.") from exc
    changes = body.model_dump(exclude_unset=True)
    subcategory_ids = changes.pop("subcategory_ids", None)
    if not changes and subcategory_ids is None:
        raise HTTPException(status_code=422, detail="Provide strategy details or issue mappings to update.")
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="Strategy name cannot be blank.")
    with _connection(write=True) as connection:
        old = connection.execute(
            text("SELECT id, subcategory_id, name, is_active FROM public.optimization_strategies WHERE id = :id FOR UPDATE"),
            {"id": strategy_id},
        ).mappings().first()
        if old is None:
            raise HTTPException(status_code=404, detail="Strategy not found.")
        if subcategory_ids is not None:
            selected = _validate_subcategories(connection, subcategory_ids)
            changes["subcategory_id"] = selected[0]
            connection.execute(
                text("DELETE FROM public.issue_strategy_mapping WHERE strategy_id = :id"),
                {"id": strategy_id},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.issue_strategy_mapping
                        (id, subcategory_id, strategy_id, relevance_score)
                    VALUES (:id, :subcategory_id, :strategy_id, 1.0)
                    """
                ),
                [
                    {"id": str(uuid.uuid4()), "subcategory_id": item, "strategy_id": strategy_id}
                    for item in selected
                ],
            )
        if changes:
            assignments = ", ".join(f"{key} = :{key}" for key in changes)
            connection.execute(
                text(f"UPDATE public.optimization_strategies SET {assignments} WHERE id = :id"),
                {**changes, "id": strategy_id},
            )
        _audit(
            connection,
            admin,
            "knowledge_base.strategy_updated",
            "optimization_strategy",
            strategy_id,
            {"before": {"name": old["name"], "is_active": old["is_active"]}, "after": changes, "subcategory_ids": subcategory_ids},
        )
        return {"id": strategy_id, "updated": True}


@router.delete("/strategies/{strategy_id}")
def deactivate_strategy(
    strategy_id: str,
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    try:
        strategy_id = str(uuid.UUID(strategy_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid strategy id.") from exc
    with _connection(write=True) as connection:
        row = connection.execute(
            text(
                "UPDATE public.optimization_strategies SET is_active = FALSE WHERE id = :id RETURNING id::text AS id, name"
            ),
            {"id": strategy_id},
        ).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Strategy not found.")
        _audit(connection, admin, "knowledge_base.strategy_deactivated", "optimization_strategy", strategy_id, dict(row))
        return {"deactivated": True, "strategy": dict(row)}


@router.get("/monitoring")
def monitoring(admin: dict[str, str] = Depends(_require_admin)) -> dict[str, Any]:
    del admin
    with _connection() as connection:
        counts = connection.execute(
            text(
                """
                SELECT
                    count(*)::int AS total_analysis_runs,
                    count(*) FILTER (WHERE lower(coalesce(status, '')) IN ('success', 'successful', 'completed', 'passed'))::int AS successful_analysis_runs,
                    count(*) FILTER (WHERE lower(coalesce(status, '')) LIKE '%fail%' OR lower(coalesce(status, '')) LIKE '%error%')::int AS failed_analysis_runs
                FROM public.analysis_runs
                """
            )
        ).mappings().one()
        failures = connection.execute(
            text(
                """
                SELECT
                    (SELECT count(*) FROM public.llm_generations
                     WHERE lower(coalesce(status, '')) LIKE '%fail%' OR lower(coalesce(status, '')) LIKE '%error%')::int AS llm_generation_failures,
                    (SELECT count(*) FROM public.benchmark_runs
                     WHERE lower(coalesce(status, '')) LIKE '%fail%' OR lower(coalesce(status, '')) LIKE '%error%')::int AS benchmark_failures,
                    (SELECT count(*) FROM public.ci_pipeline_runs
                     WHERE lower(coalesce(status, '')) LIKE '%fail%' OR lower(coalesce(status, '')) LIKE '%error%')::int AS ci_pipeline_failures
                """
            )
        ).mappings().one()
        events = connection.execute(
            text(
                """
                SELECT event_type, target_id, target_name, status, occurred_at
                FROM (
                    SELECT 'Analysis' AS event_type, ar.id::text AS target_id,
                           p.name AS target_name, ar.status, ar.created_at AS occurred_at
                    FROM public.analysis_runs ar
                    JOIN public.projects p ON p.id = ar.project_id
                    WHERE lower(coalesce(ar.status, '')) LIKE '%fail%'
                       OR lower(coalesce(ar.status, '')) LIKE '%error%'
                    UNION ALL
                    SELECT 'LLM generation', lg.id::text, p.name, lg.status, lg.created_at
                    FROM public.llm_generations lg
                    JOIN public.analysis_runs ar ON ar.id = lg.analysis_id
                    JOIN public.projects p ON p.id = ar.project_id
                    WHERE lower(coalesce(lg.status, '')) LIKE '%fail%'
                       OR lower(coalesce(lg.status, '')) LIKE '%error%'
                    UNION ALL
                    SELECT 'Benchmark', br.id::text, p.name, br.status, br.created_at
                    FROM public.benchmark_runs br
                    JOIN public.projects p ON p.id = br.project_id
                    WHERE lower(coalesce(br.status, '')) LIKE '%fail%'
                       OR lower(coalesce(br.status, '')) LIKE '%error%'
                    UNION ALL
                    SELECT 'CI pipeline', ci.id::text, p.name, ci.status, ci.created_at
                    FROM public.ci_pipeline_runs ci
                    JOIN public.projects p ON p.id = ci.project_id
                    WHERE lower(coalesce(ci.status, '')) LIKE '%fail%'
                       OR lower(coalesce(ci.status, '')) LIKE '%error%'
                ) errors
                ORDER BY occurred_at DESC NULLS LAST
                LIMIT 100
                """
            )
        ).mappings()
        recent_activity = connection.execute(
            text(
                """
                SELECT event_type, target_name, status, occurred_at
                FROM (
                    SELECT 'Analysis' AS event_type, p.name AS target_name,
                           ar.status, ar.created_at AS occurred_at
                    FROM public.analysis_runs ar JOIN public.projects p ON p.id = ar.project_id
                    UNION ALL
                    SELECT 'CI pipeline', p.name, ci.status, ci.created_at
                    FROM public.ci_pipeline_runs ci JOIN public.projects p ON p.id = ci.project_id
                ) activity
                ORDER BY occurred_at DESC NULLS LAST
                LIMIT 25
                """
            )
        ).mappings()
        return {
            "metrics": {**dict(counts), **dict(failures)},
            "health": {
                "database": "online",
                "llm_configured": LLMClient().is_configured,
            },
            "recent_errors": [dict(row) for row in events],
            "recent_activity": [dict(row) for row in recent_activity],
        }


@router.get("/audit")
def list_audit_logs(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: dict[str, str] = Depends(_require_admin),
) -> dict[str, Any]:
    del admin
    pattern = f"%{q.strip()}%"
    with _connection() as connection:
        rows = connection.execute(
            text(
                """
                SELECT id::text AS id, admin_id::text AS admin_id, admin_name, admin_email,
                       action, target_type, target_id, details, created_at
                FROM public.audit_logs
                WHERE (:q = '' OR admin_name ILIKE :pattern OR admin_email ILIKE :pattern
                       OR action ILIKE :pattern OR target_type ILIKE :pattern OR target_id ILIKE :pattern)
                ORDER BY created_at DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {"q": q.strip(), "pattern": pattern, "limit": limit, "offset": offset},
        ).mappings()
        total = connection.execute(
            text(
                """
                SELECT count(*) FROM public.audit_logs
                WHERE (:q = '' OR admin_name ILIKE :pattern OR admin_email ILIKE :pattern
                       OR action ILIKE :pattern OR target_type ILIKE :pattern OR target_id ILIKE :pattern)
                """
            ),
            {"q": q.strip(), "pattern": pattern},
        ).scalar_one()
        return {"entries": [dict(row) for row in rows], "total": int(total), "limit": limit, "offset": offset}


@router.get("/reports/{report_type}")
def download_report(
    report_type: str,
    admin: dict[str, str] = Depends(_require_admin),
) -> Response:
    reports: dict[str, tuple[str, str]] = {
        "platform-usage": (
            "metric,value",
            """
            SELECT metric, value FROM (
                SELECT 'registered_users' AS metric, count(*)::text AS value FROM public.users
                UNION ALL SELECT 'projects', count(*)::text FROM public.projects
                UNION ALL SELECT 'analyses', count(*)::text FROM public.analysis_runs
                UNION ALL SELECT 'findings', count(*)::text FROM public.findings
                UNION ALL SELECT 'optimization_candidates', count(*)::text FROM public.optimization_candidates
                UNION ALL SELECT 'benchmark_runs', count(*)::text FROM public.benchmark_runs
            ) metrics ORDER BY metric
            """,
        ),
        "user-statistics": (
            "account_type,account_status,user_count",
            """
            SELECT account_type, CASE WHEN is_active THEN 'active' ELSE 'suspended' END, count(*)::int
            FROM public.users GROUP BY account_type, is_active ORDER BY account_type, is_active
            """,
        ),
        "company-activity": (
            "company,members,active_members,projects,analyses,last_activity",
            """
            SELECT min(trim(u.company_name)), count(DISTINCT u.id)::int,
                   count(DISTINCT u.id) FILTER (WHERE u.is_active)::int,
                   count(DISTINCT p.id)::int, count(DISTINCT ar.id)::int, max(ar.created_at)
            FROM public.users u
            LEFT JOIN public.projects p ON p.user_id = u.id
            LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
            WHERE nullif(trim(u.company_name), '') IS NOT NULL
            GROUP BY lower(trim(u.company_name)) ORDER BY min(trim(u.company_name))
            """,
        ),
        "project-analysis": (
            "project,owner,company,language,status,analyses,failed_analyses,last_activity",
            """
            SELECT p.name, u.full_name, u.company_name, p.programming_language,
                   coalesce((SELECT lower(ar.status) FROM public.analysis_runs ar WHERE ar.project_id = p.id ORDER BY ar.created_at DESC LIMIT 1), 'active'),
                   count(DISTINCT ar.id)::int,
                   count(DISTINCT ar.id) FILTER (WHERE lower(coalesce(ar.status, '')) LIKE '%fail%' OR lower(coalesce(ar.status, '')) LIKE '%error%')::int,
                   max(ar.created_at)
            FROM public.projects p JOIN public.users u ON u.id = p.user_id
            LEFT JOIN public.analysis_runs ar ON ar.project_id = p.id
            GROUP BY p.id, u.full_name, u.company_name ORDER BY p.created_at DESC
            """,
        ),
        "optimization-statistics": (
            "metric,value",
            """
            SELECT metric, value FROM (
                SELECT 'candidates' AS metric, count(*)::text AS value FROM public.optimization_candidates
                UNION ALL SELECT 'accepted_optimizations', count(*)::text FROM public.optimization_decisions WHERE lower(trim(decision)) IN ('accept','accepted')
                UNION ALL SELECT 'benchmark_runs', count(*)::text FROM public.benchmark_runs
            ) metrics ORDER BY metric
            """,
        ),
        "energy-carbon": (
            "month,successful_benchmark_runs,energy_kwh,carbon_kg",
            """
            SELECT to_char(date_trunc('month', created_at), 'YYYY-MM'),
                   count(*)::int, coalesce(sum(energy_consumption_kwh), 0),
                   coalesce(sum(carbon_emissions_kg), 0)
            FROM public.benchmark_runs
            WHERE lower(coalesce(status, '')) IN ('success','successful','completed','passed')
            GROUP BY date_trunc('month', created_at)
            ORDER BY date_trunc('month', created_at)
            """,
        ),
    }
    report = reports.get(report_type)
    if report is None:
        raise HTTPException(status_code=404, detail="Unknown report type.")
    header, statement = report
    with _connection(write=True) as connection:
        rows = connection.execute(text(statement)).all()
        _audit(connection, admin, "report.generated", "report", report_type, {"row_count": len(rows)})
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(header.split(","))
    writer.writerows(rows)
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="oasis-{report_type}-{datetime.utcnow():%Y%m%d}.csv"'},
    )


@router.get("/settings")
def admin_settings(admin: dict[str, str] = Depends(_require_admin)) -> dict[str, Any]:
    with _connection() as connection:
        bootstrap_open = connection.execute(
            text("SELECT NOT EXISTS (SELECT 1 FROM public.users WHERE account_type = 'admin')")
        ).scalar_one()
    return {
        "administrator": admin,
        "security": {
            "auth_secret_configured": _admin_auth_ready(),
            "bootstrap_admin_registration_open": bool(bootstrap_open),
            "bootstrap_code_configured": bool(os.getenv("OASIS_ADMIN_CODE")),
            "database_access": "server-only",
            "rls_enabled": True,
        },
    }
